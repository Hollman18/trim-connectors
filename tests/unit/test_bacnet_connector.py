import unittest

from connectors.ot.bacnet.connector import BacnetConnector
from core.errors import ReadError
from core.schema import validate_payload


class FakeBacnetClient:
    def __init__(self, config):
        self.config = config
        self.opened = False
        self.closed = False
        self.devices = []
        self.read_map = {}
        self.read_calls = []

    def open(self):
        self.opened = True
        return True

    def close(self):
        self.closed = True

    def who_is(self, **kwargs):
        return list(self.devices)

    def read_property(self, **kwargs):
        key = (
            kwargs["address"],
            kwargs["object_type"],
            kwargs["object_instance"],
            kwargs["property_identifier"],
            kwargs.get("array_index"),
        )
        self.read_calls.append(key)
        if key not in self.read_map:
            raise ReadError(f"No fake value for {key}")
        value = self.read_map[key]
        if isinstance(value, Exception):
            raise value
        return value


class TestBacnetConnector(unittest.TestCase):
    def setUp(self):
        self.connector = BacnetConnector()

    def test_connect_dry_run_normalizes_bacnet_ip_addresses(self):
        ok = self.connector.connect({"host": "192.168.1.40", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["address"], "192.168.1.40:47808")
        self.assertEqual(self.connector.config["local_address"], "0.0.0.0:47809/24")
        self.assertEqual(self.connector._last_source["protocol"], "bacnet_ip")

    def test_connect_live_uses_fake_client_factory(self):
        fake_client = FakeBacnetClient({})
        self.connector.client_factory = lambda config: fake_client

        ok = self.connector.connect({"host": "192.168.1.40"})

        self.assertTrue(ok)
        self.assertIs(self.connector.client, fake_client)
        self.assertTrue(fake_client.opened)

    def test_read_dry_run_single_property(self):
        self.assertTrue(self.connector.connect({"host": "192.168.1.40", "dry_run": True}))

        payload = self.connector.read({
            "device_id": 1001,
            "object_identifier": "analog-input,1",
            "property_identifier": "present-value",
            "dry_run": True,
        })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["object_identifier"], "analog-input,1")
        self.assertEqual(payload["data"]["metadata"]["record_count"], 1)
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["request_count"], 1)
        validate_payload(payload)

    def test_read_live_uses_device_object_when_only_device_property_requested(self):
        fake_client = FakeBacnetClient({})
        fake_client.read_map[("192.168.1.40:47808", "device", 1001, "object-name", None)] = {
            "value": "AHU-1",
            "datatype": "CharacterString",
        }
        self.connector.client_factory = lambda config: fake_client
        self.assertTrue(self.connector.connect({"host": "192.168.1.40", "device_id": 1001}))

        payload = self.connector.read({"property_identifier": "object-name"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], "AHU-1")
        self.assertIn("preflight_summary", payload["data"]["metadata"])
        validate_payload(payload)

    def test_read_live_returns_partial_when_one_request_fails(self):
        fake_client = FakeBacnetClient({})
        fake_client.read_map[("192.168.1.40:47808", "analog-input", 1, "present-value", None)] = {
            "value": 21.5,
            "datatype": "Real",
        }
        fake_client.read_map[("192.168.1.40:47808", "analog-input", 2, "present-value", None)] = ReadError("Property unavailable")
        self.connector.client_factory = lambda config: fake_client
        self.assertTrue(self.connector.connect({"host": "192.168.1.40"}))

        payload = self.connector.read({
            "requests": [
                {"object_identifier": "analog-input,1", "property_identifier": "present-value"},
                {"object_identifier": "analog-input,2", "property_identifier": "present-value"},
            ]
        })

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")
        validate_payload(payload)

    def test_read_supports_profiles(self):
        fake_client = FakeBacnetClient({})
        fake_client.read_map[("192.168.1.40:47808", "analog-input", 1, "present-value", None)] = {
            "value": 18.0,
            "datatype": "Real",
        }
        self.connector.client_factory = lambda config: fake_client
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.40",
            "profiles": {
                "ahu_status": {
                    "domain": "production",
                    "requests": [
                        {"object_identifier": "analog-input,1", "property_identifier": "present-value"}
                    ]
                }
            }
        }))

        payload = self.connector.read({"profile": "ahu_status"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["metadata"]["profile"], "ahu_status")
        validate_payload(payload)

    def test_test_live_returns_discovery_summary(self):
        fake_client = FakeBacnetClient({})
        fake_client.devices = [{"device_id": 1001, "address": "192.168.1.40:47808"}]
        self.connector.client_factory = lambda config: fake_client
        self.assertTrue(self.connector.connect({"host": "192.168.1.40", "device_id": 1001}))

        payload = self.connector.test()

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["discovered_device_count"], 1)
        validate_payload(payload)

    def test_discover_live_enriches_devices_with_standard_properties(self):
        fake_client = FakeBacnetClient({})
        fake_client.devices = [{"device_id": 1001, "address": "192.168.1.40:47808"}]
        fake_client.read_map[("192.168.1.40:47808", "device", 1001, "object-name", None)] = {"value": "AHU-1"}
        fake_client.read_map[("192.168.1.40:47808", "device", 1001, "vendor-name", None)] = {"value": "Acme Controls"}
        fake_client.read_map[("192.168.1.40:47808", "device", 1001, "model-name", None)] = {"value": "BAC-1000"}
        fake_client.read_map[("192.168.1.40:47808", "device", 1001, "description", None)] = {"value": "Air handler"}
        self.connector.client_factory = lambda config: fake_client
        self.assertTrue(self.connector.connect({"host": "192.168.1.40"}))

        items = self.connector.discover()

        devices = [item for item in items if item.get("type") == "devices"][0]
        self.assertEqual(devices["items"][0]["object_name"], "AHU-1")
        self.assertEqual(devices["items"][0]["vendor_name"], "Acme Controls")

    def test_invalid_discovery_limits_fail_connect(self):
        ok = self.connector.connect({"host": "192.168.1.40", "discover_low_limit": 2000, "discover_high_limit": 1000})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

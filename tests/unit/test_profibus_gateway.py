import unittest

from connectors.ot.profibus_gateway.connector import ProfibusGatewayConnector
from core.schema import validate_payload


class TestProfibusGatewayConnector(unittest.TestCase):
    def setUp(self):
        self.connector = ProfibusGatewayConnector()

    def test_connect_dry_run_defaults_to_opcua(self):
        ok = self.connector.connect({"host": "10.0.0.15", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["gateway_protocol"], "opcua")
        self.assertEqual(self.connector._delegate_protocol, "opcua")
        self.assertEqual(self.connector._last_source["protocol"], "profibus_gateway")
        self.assertFalse(self.connector.test()["data"]["metadata"]["native_profibus"])

    def test_connect_modbus_dry_run(self):
        ok = self.connector.connect({
            "host": "10.0.0.20",
            "gateway_protocol": "modbus_tcp",
            "port": 502,
            "unit": 2,
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.config["gateway_protocol"], "modbus_tcp")
        self.assertEqual(self.connector._delegate_protocol, "modbus_tcp")
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["gateway_protocol"], "modbus_tcp")
        validate_payload(payload)

    def test_read_opcua_profile_inherits_indirect_metadata(self):
        self.assertTrue(self.connector.connect({
            "host": "10.0.0.15",
            "dry_run": True,
            "profiles": {
                "line_1": {
                    "domain": "telemetry",
                    "node_ids": ["ns=2;s=Line1.Speed", "ns=2;s=Line1.State"]
                }
            }
        }))
        payload = self.connector.read({"profile": "line_1"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["connector"], "profibus_gateway")
        self.assertEqual(payload["data"]["domain"], "raw")
        self.assertEqual(payload["data"]["metadata"]["profibus_access"], "indirect")
        self.assertEqual(payload["data"]["metadata"]["gateway_protocol"], "opcua")
        self.assertFalse(payload["data"]["metadata"]["native_profibus"])
        validate_payload(payload)

    def test_read_modbus_query_delegates(self):
        self.assertTrue(self.connector.connect({
            "host": "10.0.0.20",
            "gateway_protocol": "modbus_tcp",
            "unit": 1,
            "dry_run": True,
        }))
        payload = self.connector.read({"function": "holding", "address": 0, "count": 2})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["gateway_protocol"], "modbus_tcp")
        validate_payload(payload)

    def test_discover_includes_profile_summary(self):
        self.assertTrue(self.connector.connect({
            "host": "10.0.0.15",
            "dry_run": True,
            "profiles": {
                "line_1": {
                    "domain": "telemetry",
                    "node_ids": ["ns=2;s=Line1.Speed"]
                }
            }
        }))
        items = self.connector.discover()
        self.assertTrue(items)
        profile_items = [item for item in items if item.get("type") == "profiles"]
        self.assertEqual(len(profile_items), 1)
        self.assertEqual(profile_items[0]["profiles"][0]["name"], "line_1")
        self.assertFalse(profile_items[0]["native_profibus"])

    def test_unknown_profile_returns_config_error(self):
        self.assertTrue(self.connector.connect({"host": "10.0.0.15", "dry_run": True}))
        payload = self.connector.read({"profile": "missing_profile"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_invalid_protocol_rejected(self):
        ok = self.connector.connect({"host": "10.0.0.15", "gateway_protocol": "rest", "dry_run": True})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)


if __name__ == "__main__":
    unittest.main()

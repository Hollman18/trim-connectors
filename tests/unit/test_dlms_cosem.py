import unittest

from connectors.ot.dlms_cosem.connector import DLMSCosemConnector
from core.errors import TransientConnectionError


class FakeDlmsClient:
    def __init__(self, *, read_results=None, association_objects=None, ping_result=None, open_result=True):
        self.read_results = list(read_results or [])
        self.association_objects = list(association_objects or [])
        self.ping_result = ping_result or {"status": "ok", "mode": "association_open"}
        self.open_result = open_result
        self.closed = False
        self.read_calls = []
        self.ping_calls = []
        self.association_calls = []

    def open(self):
        if isinstance(self.open_result, Exception):
            raise self.open_result
        return self.open_result

    def close(self):
        self.closed = True

    def ping(self, test_point=None):
        self.ping_calls.append(test_point)
        if isinstance(self.ping_result, Exception):
            raise self.ping_result
        return self.ping_result

    def read_points(self, requests, *, use_get_many=True):
        self.read_calls.append({"requests": requests, "use_get_many": use_get_many})
        if not self.read_results:
            raise AssertionError("No fake DLMS read result queued")
        result = self.read_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def list_association_objects(self, *, limit=50):
        self.association_calls.append({"limit": limit})
        return self.association_objects[:limit]


class TestDLMSCosemConnector(unittest.TestCase):
    def setUp(self):
        self.connector = DLMSCosemConnector()
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "dry_run": True}))

    def test_connect_dry_run_tcp(self):
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["transport"], "tcp")
        self.assertEqual(self.connector.config["port"], 4059)

    def test_connect_validates_gateway_requires_server_physical_address(self):
        c = DLMSCosemConnector()
        self.assertFalse(c.connect({"transport": "gateway", "host": "10.0.0.10"}))
        self.assertFalse(c.connected)

    def test_connect_validates_lls_password_requirement(self):
        c = DLMSCosemConnector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "auth_mode": "lls"}))
        self.assertFalse(c.connected)

    def test_connect_validates_hls_gmac_material(self):
        c = DLMSCosemConnector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "auth_mode": "hls_gmac"}))
        self.assertFalse(c.connected)

    def test_read_single_point_dry_run(self):
        payload = self.connector.read({"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2, "engineering_unit": "kWh", "domain": "energy"})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["interface"], "register")
        self.assertEqual(record["obis"], "1.0.1.8.0.255")
        self.assertEqual(record["engineering_unit"], "kWh")
        self.assertEqual(record["quality"], "simulated")
        metadata = payload["data"]["metadata"]
        self.assertIn("addressing", metadata)
        self.assertIn("session", metadata)
        self.assertIn("preflight_summary", metadata)

    def test_read_multiple_points_dry_run(self):
        payload = self.connector.read({
            "points": [
                {"interface": "clock", "obis": "0.0.1.0.0.255", "attribute": 2, "name": "meter_clock"},
                {"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2, "name": "energy_total", "domain": "energy"},
            ]
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["request_count"], 2)

    def test_read_rejects_bad_obis(self):
        payload = self.connector.read({"interface": "register", "obis": "1.0.bad", "attribute": 2})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_interface_and_class_id_must_match(self):
        payload = self.connector.read({"interface": "register", "class_id": 8, "obis": "1.0.1.8.0.255", "attribute": 2})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_profile_mode(self):
        c = DLMSCosemConnector()
        c.connect({
            "host": "127.0.0.1",
            "dry_run": True,
            "profiles": {
                "billing": {
                    "domain": "energy",
                    "points": [
                        {"interface": "clock", "obis": "0.0.1.0.0.255", "attribute": 2, "name": "clock"},
                        {"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2, "name": "import_total", "engineering_unit": "kWh"},
                    ]
                }
            },
        })
        payload = c.read({"profile": "billing"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "energy")
        self.assertEqual(payload["data"]["metadata"]["profile"], "billing")
        self.assertEqual(len(payload["data"]["records"]), 2)

    def test_unknown_profile_returns_error(self):
        payload = self.connector.read({"profile": "missing"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_live_connect_and_read_with_fake_client(self):
        fake_client = FakeDlmsClient(read_results=[[{"value": 1234, "raw_hex": "0902abcd", "class_id": 3, "attribute": 2}, {"value": "2026-04-20T00:00:00Z", "raw_hex": "0c13...", "class_id": 8, "attribute": 2}]])
        c = DLMSCosemConnector()
        c.client_factory = lambda config: fake_client

        ok = c.connect({"host": "10.0.0.8", "use_get_many": True})
        self.assertTrue(ok)
        self.assertTrue(c.connected)

        payload = c.read({
            "reads": [
                {"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2, "name": "energy_total", "engineering_unit": "kWh"},
                {"interface": "clock", "obis": "0.0.1.0.0.255", "attribute": 2, "name": "meter_clock"},
            ]
        })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["records"][0]["decoded"], 1234.0)
        self.assertEqual(fake_client.read_calls[0]["use_get_many"], True)

    def test_live_read_returns_partial_on_bad_point(self):
        fake_client = FakeDlmsClient(read_results=[[{"value": 55, "raw_hex": "0037", "class_id": 3, "attribute": 2}, "bad-payload"]])
        c = DLMSCosemConnector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.9"}))

        payload = c.read({"points": [{"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2}, {"interface": "clock", "obis": "0.0.1.0.0.255", "attribute": 2}]})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_live_read_reconnects_once_after_transient_failure(self):
        first_client = FakeDlmsClient(read_results=[TransientConnectionError("socket reset")])
        second_client = FakeDlmsClient(read_results=[[{"value": 9, "raw_hex": "0009", "class_id": 3, "attribute": 2}]])
        clients = [first_client, second_client]

        c = DLMSCosemConnector()
        c.client_factory = lambda config: clients.pop(0)
        self.assertTrue(c.connect({"host": "10.0.0.10", "max_retries": 0}))

        payload = c.read({"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2, "name": "starts"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["decoded"], 9.0)
        self.assertTrue(first_client.closed)
        self.assertIs(c.client, second_client)

    def test_test_calls_ping(self):
        fake_client = FakeDlmsClient(ping_result={"status": "ok", "mode": "point_read"})
        c = DLMSCosemConnector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.11", "test_point": {"interface": "clock", "obis": "0.0.1.0.0.255", "attribute": 2}}))

        payload = c.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["health"], "ok")
        self.assertEqual(len(fake_client.ping_calls), 1)

    def test_discover_is_honest_and_can_expose_association_view(self):
        fake_client = FakeDlmsClient(association_objects=[{"index": 0, "class_id": 3, "interface": "register", "obis": "1.0.1.8.0.255"}])
        c = DLMSCosemConnector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.12"}))

        items = c.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "notes")
        notes = " ".join(items[0]["relation"]).lower()
        self.assertIn("association view", notes)
        self.assertTrue(any(item["type"] == "session_semantics" for item in items))
        self.assertTrue(any(item["type"] == "preflight_summary" for item in items))
        association = [item for item in items if item["type"] == "association_view"]
        self.assertEqual(len(association), 1)
        self.assertEqual(association[0]["items"][0]["obis"], "1.0.1.8.0.255")


if __name__ == "__main__":
    unittest.main()

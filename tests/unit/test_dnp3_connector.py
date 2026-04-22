import unittest

from connectors.ot.dnp3.connector import DNP3Connector
from core.errors import TransientConnectionError


class FakeDNP3Client:
    def __init__(self, *, read_results=None, integrity_results=None, open_result=True):
        self.read_results = list(read_results or [])
        self.integrity_results = list(integrity_results or [])
        self.open_result = open_result
        self.closed = False
        self.read_calls = []
        self.integrity_calls = []

    def open(self):
        if isinstance(self.open_result, Exception):
            raise self.open_result
        return self.open_result

    def close(self):
        self.closed = True

    def read_points(self, requests, *, timeout_seconds=5.0):
        self.read_calls.append({"requests": requests, "timeout_seconds": timeout_seconds})
        if not self.read_results:
            raise AssertionError("No fake read result queued")
        result = self.read_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def integrity_poll(self, *, timeout_seconds=5.0):
        self.integrity_calls.append({"timeout_seconds": timeout_seconds})
        if self.integrity_results:
            result = self.integrity_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return {"status": "ok", "mode": "integrity_poll"}


class TestDNP3Connector(unittest.TestCase):
    def setUp(self):
        self.connector = DNP3Connector()
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "dry_run": True}))

    def test_connect_dry_run_tcp(self):
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["transport"], "tcp")
        self.assertEqual(self.connector.config["port"], 20000)

    def test_connect_validates_serial_requirements(self):
        c = DNP3Connector()
        self.assertFalse(c.connect({"transport": "serial", "baudrate": 9600}))
        self.assertFalse(c.connected)

    def test_connect_validates_point_limit_config(self):
        c = DNP3Connector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "read_max_points": 0}))
        self.assertFalse(c.connected)

    def test_read_single_point_dry_run(self):
        payload = self.connector.read({"point_type": "analog_input", "index": 7, "variation": 1, "engineering_unit": "kW"})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["point_type"], "analog_input")
        self.assertEqual(record["index"], 7)
        self.assertEqual(record["engineering_unit"], "kW")
        self.assertEqual(record["quality"], "simulated")
        metadata = payload["data"]["metadata"]
        self.assertIn("addressing", metadata)
        self.assertIn("session", metadata)
        self.assertIn("preflight_summary", metadata)

    def test_read_multiple_points_dry_run(self):
        payload = self.connector.read(
            {
                "points": [
                    {"point_type": "binary_input", "index": 0, "name": "breaker_a"},
                    {"point_type": "counter", "index": 3, "name": "starts"},
                ]
            }
        )
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["request_count"], 2)

    def test_read_rejects_missing_index(self):
        payload = self.connector.read({"point_type": "analog_input"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_group_and_point_type_must_match(self):
        payload = self.connector.read({"point_type": "analog_input", "group": 1, "index": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_profile_mode(self):
        c = DNP3Connector()
        c.connect(
            {
                "host": "127.0.0.1",
                "dry_run": True,
                "profiles": {
                    "feeder_a": {
                        "domain": "energy",
                        "points": [
                            {"point_type": "binary_input", "index": 0, "name": "breaker"},
                            {"point_type": "analog_input", "index": 1, "name": "voltage", "engineering_unit": "V"},
                        ]
                    }
                },
            }
        )
        payload = c.read({"profile": "feeder_a"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "energy")
        self.assertEqual(payload["data"]["metadata"]["profile"], "feeder_a")
        self.assertEqual(len(payload["data"]["records"]), 2)

    def test_unknown_profile_returns_error(self):
        payload = self.connector.read({"profile": "missing"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_live_connect_and_read_with_fake_client(self):
        fake_client = FakeDNP3Client(
            read_results=[
                [
                    {"status": "ok", "value": 123.4, "group": 30, "variation": 1, "point_type": "analog_input", "flags": {"online": True}},
                    {"status": "ok", "value": True, "group": 1, "variation": 2, "point_type": "binary_input", "flags": {"online": True}},
                ]
            ],
            integrity_results=[{"status": "ok", "class0": True}],
        )
        c = DNP3Connector()
        c.client_factory = lambda config: fake_client

        ok = c.connect({"host": "10.0.0.8", "port": 20000, "master_address": 3, "outstation_address": 1024})
        self.assertTrue(ok)
        self.assertTrue(c.connected)

        payload = c.read(
            {
                "requests": [
                    {"point_type": "analog_input", "index": 5, "name": "power_kw", "scale": 1.0, "offset": 0.0},
                    {"point_type": "binary_input", "index": 1, "name": "closed"},
                ]
            }
        )

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["records"][0]["decoded"], 123.4)
        self.assertEqual(payload["data"]["records"][1]["decoded"], True)
        self.assertEqual(fake_client.read_calls[0]["requests"][0]["group"], 30)

    def test_live_read_returns_partial_on_bad_point(self):
        fake_client = FakeDNP3Client(
            read_results=[
                [
                    {"status": "ok", "value": 55, "group": 20, "point_type": "counter"},
                    {"status": "error", "message": "unknown index", "group": 30, "point_type": "analog_input"},
                ]
            ]
        )
        c = DNP3Connector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.9"}))

        payload = c.read({"points": [{"point_type": "counter", "index": 1}, {"point_type": "analog_input", "index": 9}]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_live_read_reconnects_once_after_transient_failure(self):
        first_client = FakeDNP3Client(read_results=[TransientConnectionError("socket reset")])
        second_client = FakeDNP3Client(read_results=[[{"status": "ok", "value": 9, "group": 20, "point_type": "counter"}]])
        clients = [first_client, second_client]

        c = DNP3Connector()
        c.client_factory = lambda config: clients.pop(0)
        self.assertTrue(c.connect({"host": "10.0.0.10", "max_retries": 0}))

        payload = c.read({"point_type": "counter", "index": 2, "name": "starts"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["decoded"], 9.0)
        self.assertTrue(first_client.closed)
        self.assertIs(c.client, second_client)

    def test_test_calls_integrity_poll(self):
        fake_client = FakeDNP3Client(integrity_results=[{"status": "ok", "class0": True, "device_restart": False}])
        c = DNP3Connector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.11"}))

        payload = c.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["health"], "ok")
        self.assertEqual(len(fake_client.integrity_calls), 1)

    def test_discover_is_honest_about_limitations(self):
        items = self.connector.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "notes")
        notes = " ".join(items[0]["relation"]).lower()
        self.assertIn("does not expose a standard self-describing point browse model", notes)
        self.assertTrue(any(item["type"] == "session_semantics" for item in items))
        self.assertTrue(any(item["type"] == "preflight_summary" for item in items))
        self.assertIn("profiles", str(items).lower())


if __name__ == "__main__":
    unittest.main()

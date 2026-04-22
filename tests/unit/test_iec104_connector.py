import unittest

from connectors.ot.iec104.connector import IEC104Connector
from core.errors import TransientConnectionError


class FakeIEC104Client:
    def __init__(self, *, read_results=None, test_results=None, interrogation_results=None, open_result=True):
        self.read_results = list(read_results or [])
        self.test_results = list(test_results or [])
        self.interrogation_results = list(interrogation_results or [])
        self.open_result = open_result
        self.closed = False
        self.read_calls = []
        self.test_calls = []
        self.interrogation_calls = []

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

    def test(self, *, timeout_seconds=5.0):
        self.test_calls.append({"timeout_seconds": timeout_seconds})
        if self.test_results:
            result = self.test_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return {"status": "ok", "connected": True}

    def interrogation(self, *, counter=False, timeout_seconds=5.0):
        self.interrogation_calls.append({"counter": counter, "timeout_seconds": timeout_seconds})
        if self.interrogation_results:
            result = self.interrogation_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return {"status": "ok", "mode": "counter_interrogation" if counter else "interrogation"}


class TestIEC104Connector(unittest.TestCase):
    def setUp(self):
        self.connector = IEC104Connector()
        self.assertTrue(self.connector.connect({"host": "127.0.0.1", "dry_run": True}))

    def test_connect_dry_run_defaults(self):
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["port"], 2404)
        self.assertEqual(self.connector.config["common_address"], 1)
        self.assertEqual(self.connector.config["init_mode"], "INTERROGATION")

    def test_connect_validates_host(self):
        c = IEC104Connector()
        self.assertFalse(c.connect({"host": ""}))
        self.assertFalse(c.connected)

    def test_connect_validates_read_limit(self):
        c = IEC104Connector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "read_max_points": 0}))
        self.assertFalse(c.connected)

    def test_read_single_point_dry_run(self):
        payload = self.connector.read({"asdu_type": "M_ME_NC_1", "io_address": 7, "engineering_unit": "kW"})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["asdu_type"], "M_ME_NC_1")
        self.assertEqual(record["io_address"], 7)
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
                    {"asdu_type": "single_point", "io_address": 11, "name": "breaker_a"},
                    {"asdu_type": "counter", "io_address": 13, "name": "starts"},
                ]
            }
        )
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["request_count"], 2)

    def test_read_rejects_missing_io_address(self):
        payload = self.connector.read({"asdu_type": "M_ME_NC_1"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_unknown_asdu_type(self):
        payload = self.connector.read({"asdu_type": "M_UNKNOWN", "io_address": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_profile_mode(self):
        c = IEC104Connector()
        c.connect(
            {
                "host": "127.0.0.1",
                "dry_run": True,
                "profiles": {
                    "feeder_a": {
                        "domain": "energy",
                        "points": [
                            {"asdu_type": "M_SP_NA_1", "io_address": 11, "name": "breaker"},
                            {"asdu_type": "M_ME_NC_1", "io_address": 12, "name": "voltage", "engineering_unit": "V"},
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
        fake_client = FakeIEC104Client(
            read_results=[
                [
                    {"status": "ok", "value": 123.4, "io_address": 11, "asdu_type": "M_ME_NC_1", "quality": "good"},
                    {"status": "ok", "value": True, "io_address": 12, "asdu_type": "M_SP_NA_1", "quality": "good"},
                ]
            ],
            test_results=[{"status": "ok", "connected": True}],
        )
        c = IEC104Connector()
        c.client_factory = lambda config: fake_client

        ok = c.connect({"host": "10.0.0.8", "port": 2404, "common_address": 47})
        self.assertTrue(ok)
        self.assertTrue(c.connected)

        payload = c.read(
            {
                "requests": [
                    {"asdu_type": "M_ME_NC_1", "io_address": 11, "name": "power_kw"},
                    {"asdu_type": "M_SP_NA_1", "io_address": 12, "name": "closed"},
                ]
            }
        )

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["records"][0]["decoded"], 123.4)
        self.assertEqual(payload["data"]["records"][1]["decoded"], True)
        self.assertEqual(fake_client.read_calls[0]["requests"][0]["asdu_type"], "M_ME_NC_1")

    def test_live_read_runs_interrogation_when_requested(self):
        fake_client = FakeIEC104Client(
            read_results=[[{"status": "ok", "value": 55, "io_address": 10, "asdu_type": "M_IT_NA_1", "quality": "good"}]],
            interrogation_results=[{"status": "ok", "mode": "interrogation"}],
        )
        c = IEC104Connector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.9"}))

        payload = c.read({"asdu_type": "M_IT_NA_1", "io_address": 10, "interrogation": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(fake_client.interrogation_calls), 1)
        self.assertFalse(fake_client.interrogation_calls[0]["counter"])

    def test_live_read_returns_partial_on_bad_point(self):
        fake_client = FakeIEC104Client(
            read_results=[
                [
                    {"status": "ok", "value": 55, "io_address": 10, "asdu_type": "M_IT_NA_1", "quality": "good"},
                    {"status": "error", "message": "unknown ioa", "io_address": 99, "asdu_type": "M_ME_NC_1"},
                ]
            ]
        )
        c = IEC104Connector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.9"}))

        payload = c.read({"points": [{"asdu_type": "M_IT_NA_1", "io_address": 10}, {"asdu_type": "M_ME_NC_1", "io_address": 99}]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_live_read_reconnects_once_after_transient_failure(self):
        first_client = FakeIEC104Client(read_results=[TransientConnectionError("socket reset")])
        second_client = FakeIEC104Client(read_results=[[{"status": "ok", "value": 9, "io_address": 13, "asdu_type": "M_IT_NA_1", "quality": "good"}]])
        clients = [first_client, second_client]

        c = IEC104Connector()
        c.client_factory = lambda config: clients.pop(0)
        self.assertTrue(c.connect({"host": "10.0.0.10", "max_retries": 0}))

        payload = c.read({"asdu_type": "M_IT_NA_1", "io_address": 13, "name": "starts"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["decoded"], 9.0)
        self.assertTrue(first_client.closed)
        self.assertIs(c.client, second_client)

    def test_test_calls_fake_health_check(self):
        fake_client = FakeIEC104Client(test_results=[{"status": "ok", "connected": True, "active": True}])
        c = IEC104Connector()
        c.client_factory = lambda config: fake_client
        self.assertTrue(c.connect({"host": "10.0.0.11"}))

        payload = c.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["health"], "ok")
        self.assertEqual(len(fake_client.test_calls), 1)

    def test_discover_is_honest_about_limitations(self):
        items = self.connector.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "notes")
        notes = " ".join(items[0]["relation"]).lower()
        self.assertIn("does not provide a universal self-describing browse tree", notes)
        self.assertTrue(any(item["type"] == "session_semantics" for item in items))
        self.assertTrue(any(item["type"] == "preflight_summary" for item in items))
        self.assertIn("profiles", str(items).lower())


if __name__ == "__main__":
    unittest.main()

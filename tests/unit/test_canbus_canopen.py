import unittest

from connectors.ot.canbus_canopen.connector import CanbusCanopenConnector
from core.errors import TransientConnectionError


class FakeCanClient:
    def __init__(self, *, messages=None, sdo_results=None, scan_nodes=None, open_result=True, health=None):
        self.messages = list(messages or [])
        self.sdo_results = list(sdo_results or [])
        self.scan_nodes_result = list(scan_nodes or [])
        self.open_result = open_result
        self.health = health or {"status": "ok", "channel_info": "virtual-test"}
        self.closed = False
        self.recv_calls = []
        self.sdo_calls = []
        self.scan_calls = []

    def open(self):
        if isinstance(self.open_result, Exception):
            raise self.open_result
        return {"channel_info": "virtual-test", "interface": "virtual", "channel": "test"}

    def close(self):
        self.closed = True

    def healthcheck(self):
        return dict(self.health)

    def describe_bus(self):
        return {"channel_info": "virtual-test", "interface": "virtual", "channel": "test"}

    def recv_messages(self, *, timeout_seconds, max_messages):
        self.recv_calls.append({"timeout_seconds": timeout_seconds, "max_messages": max_messages})
        if not self.messages:
            return []
        result = self.messages.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def sdo_read(self, *, node_id, index, subindex=0, object_dictionary=None):
        self.sdo_calls.append({"node_id": node_id, "index": index, "subindex": subindex, "object_dictionary": object_dictionary})
        if not self.sdo_results:
            raise AssertionError("No fake SDO result queued")
        result = self.sdo_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def scan_canopen(self, *, search_duration_seconds):
        self.scan_calls.append(search_duration_seconds)
        return list(self.scan_nodes_result)


class TestCanbusCanopenConnector(unittest.TestCase):
    def setUp(self):
        self.c = CanbusCanopenConnector()
        self.assertTrue(self.c.connect({"interface": "virtual", "channel": "test", "dry_run": True}))

    def test_connect_dry_run(self):
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.config["interface"], "virtual")
        self.assertEqual(self.c.config["channel"], "test")

    def test_connect_requires_channel(self):
        c = CanbusCanopenConnector()
        self.assertFalse(c.connect({"interface": "socketcan"}))
        self.assertFalse(c.connected)
        self.assertEqual(c._last_connect_error["code"], "config_error")

    def test_raw_read_dry_run(self):
        payload = self.c.read({"mode": "raw", "max_messages": 2, "decode_ascii": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")
        self.assertEqual(payload["data"]["metadata"]["record_count"], 2)
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["mode"], "raw")

    def test_raw_read_filters_messages(self):
        fake = FakeCanClient(
            messages=[[
                {"timestamp": 1.0, "arbitration_id": 0x181, "is_extended_id": False, "is_remote_frame": False, "is_error_frame": False, "dlc": 2, "data": [1, 2], "data_hex": "0102", "channel": "test"},
                {"timestamp": 1.1, "arbitration_id": 0x182, "is_extended_id": False, "is_remote_frame": False, "is_error_frame": False, "dlc": 2, "data": [3, 4], "data_hex": "0304", "channel": "test"},
            ]]
        )
        c = CanbusCanopenConnector()
        c.client_factory = lambda config: fake
        self.assertTrue(c.connect({"interface": "virtual", "channel": "test"}))

        payload = c.read({"mode": "raw", "max_messages": 10, "arbitration_id": "0x182"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["data"]["records"][0]["arbitration_id"], 0x182)

    def test_canopen_single_dry_run(self):
        payload = self.c.read({"mode": "canopen_sdo", "node_id": 5, "index": "0x1000", "subindex": 0})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["node_id"], 5)
        self.assertEqual(record["index"], 0x1000)
        self.assertEqual(record["quality"], "simulated")

    def test_canopen_batch_profile(self):
        c = CanbusCanopenConnector()
        self.assertTrue(c.connect({
            "interface": "virtual",
            "channel": "test",
            "dry_run": True,
            "canopen_enabled": True,
            "profiles": {
                "drive_a": {
                    "mode": "canopen_batch",
                    "requests": [
                        {"node_id": 3, "index": "0x1000", "subindex": 0, "datatype": "hex", "name": "device_type"},
                        {"node_id": 3, "index": "0x1018", "subindex": 1, "datatype": "uint32", "name": "vendor_id"}
                    ]
                }
            }
        }))

        payload = c.read({"profile": "drive_a"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["request_count"], 2)
        self.assertEqual(payload["data"]["records"][0]["name"], "device_type")

    def test_live_sdo_read_with_fake_client(self):
        fake = FakeCanClient(sdo_results=[{"raw_hex": "3412", "node_id": 4, "index": 0x1018, "subindex": 1}])
        c = CanbusCanopenConnector()
        c.client_factory = lambda config: fake
        self.assertTrue(c.connect({"interface": "virtual", "channel": "test", "canopen_enabled": True}))

        payload = c.read({"mode": "canopen_sdo", "node_id": 4, "index": "0x1018", "subindex": 1, "datatype": "uint16"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["decoded"], 0x1234)
        self.assertEqual(payload["data"]["metadata"]["record_count"], 1)
        self.assertEqual(fake.sdo_calls[0]["node_id"], 4)

    def test_live_read_reconnects_once_after_transient_failure(self):
        first = FakeCanClient(messages=[TransientConnectionError("socket reset")])
        second = FakeCanClient(messages=[[{"timestamp": 1.0, "arbitration_id": 0x181, "is_extended_id": False, "is_remote_frame": False, "is_error_frame": False, "dlc": 1, "data": [7], "data_hex": "07", "channel": "test"}]])
        clients = [first, second]

        c = CanbusCanopenConnector()
        c.client_factory = lambda config: clients.pop(0)
        self.assertTrue(c.connect({"interface": "virtual", "channel": "test", "max_retries": 0}))

        payload = c.read({"mode": "raw", "max_messages": 1})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["data"], [7])
        self.assertTrue(first.closed)
        self.assertIs(c.client, second)

    def test_test_returns_last_connect_error(self):
        c = CanbusCanopenConnector()
        self.assertFalse(c.connect({"interface": "bogus", "channel": "test"}))
        payload = c.test()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_discover_honest_limitations_and_nodes(self):
        fake = FakeCanClient(scan_nodes=[3, 9])
        c = CanbusCanopenConnector()
        c.client_factory = lambda config: fake
        self.assertTrue(c.connect({"interface": "virtual", "channel": "test", "canopen_enabled": True}))

        items = c.discover()

        self.assertEqual(items[0]["type"], "notes")
        self.assertTrue(any(item["type"] == "supported_interfaces" for item in items))
        self.assertTrue(any(item["type"] == "preflight" for item in items))
        self.assertTrue(any(item["type"] == "canopen_nodes" and item.get("count") == 2 for item in items))


if __name__ == "__main__":
    unittest.main()

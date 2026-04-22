import struct
import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.omron_fins.connector import OmronFinsConnector
from core.schema import validate_payload


class FakeFinsMemoryAreas:
    DATA_MEMORY_WORD = 0x82
    CIO_WORD = 0xB0
    WORK_WORD = 0xB1
    HOLDING_WORD = 0xB2
    AUXILIARY_WORD = 0xB3
    EM_WORD = 0xA0
    TIMER_WORD = 0x89
    COUNTER_WORD = 0x09


class FakeFinsConnection:
    def __init__(self, transport):
        self.transport = transport
        self.connected = False
        self.closed = False
        self.connect_calls = []
        self.read_calls = []
        self.responses = {}
        self.fail_next_read = None
        self.dest_net_add = None
        self.dest_node_add = None
        self.dest_unit_add = None
        self.srce_net_add = None
        self.srce_node_add = None
        self.srce_unit_add = None
        self.icf = None
        self.gct = None
        self.sid = None
        self.timeout = None

    def connect(self, host, port=None):
        self.connect_calls.append((host, port))
        self.connected = True
        return True

    def close(self):
        self.closed = True
        self.connected = False

    def memory_area_read(self, area_code, address_bytes, count):
        self.read_calls.append((area_code, bytes(address_bytes), count))
        if self.fail_next_read is not None:
            failure = self.fail_next_read
            self.fail_next_read = None
            raise failure
        key = (area_code, bytes(address_bytes), count)
        return self.responses[key]


class FakeUdpModule:
    def __init__(self, clients):
        self._clients = list(clients)

    def UDPFinsConnection(self):
        if not self._clients:
            raise AssertionError("No fake UDP clients left")
        return self._clients.pop(0)


class FakeTcpModule:
    def __init__(self, clients):
        self._clients = list(clients)

    def TCPFinsConnection(self):
        if not self._clients:
            raise AssertionError("No fake TCP clients left")
        return self._clients.pop(0)


def fins_ok(payload_bytes):
    return bytes([0] * 12) + bytes([0x00, 0x00]) + bytes(payload_bytes)


class TestOmronFinsConnector(unittest.TestCase):
    def setUp(self):
        self.connector = OmronFinsConnector()

    def _patch_fins(self, *, udp_clients=None, tcp_clients=None):
        fake_fins = types.SimpleNamespace(FinsPLCMemoryAreas=FakeFinsMemoryAreas)
        fake_udp = FakeUdpModule(udp_clients or [])
        fake_tcp = FakeTcpModule(tcp_clients or [])
        return patch.dict(sys.modules, {"fins": fake_fins, "fins.udp": fake_udp, "fins.tcp": fake_tcp})

    def test_connect_dry_run(self):
        ok = self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["transport"], "udp")

    def test_connect_live_udp_sets_nodes(self):
        fake_client = FakeFinsConnection("udp")
        with self._patch_fins(udp_clients=[fake_client]):
            ok = self.connector.connect({
                "host": "10.0.0.5",
                "transport": "udp",
                "destination_node": 10,
                "source_node": 25,
                "destination_unit": 0,
                "source_unit": 0,
            })

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(fake_client.connect_calls[0], ("10.0.0.5", None))
        self.assertEqual(fake_client.dest_node_add, 10)
        self.assertEqual(fake_client.srce_node_add, 25)

    def test_connect_live_tcp_uses_port(self):
        fake_client = FakeFinsConnection("tcp")
        with self._patch_fins(tcp_clients=[fake_client]):
            ok = self.connector.connect({"host": "10.0.0.6", "transport": "tcp", "port": 9600})

        self.assertTrue(ok)
        self.assertEqual(fake_client.connect_calls[0], ("10.0.0.6", 9600))

    def test_connect_without_dependency_fails_cleanly(self):
        with patch.dict(sys.modules, {}, clear=False):
            ok = self.connector.connect({"host": "10.0.0.5"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_simple(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "DM100", "datatype": "uint16", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["datatype"], "uint16")
        self.assertEqual(payload["data"]["records"][0]["quality"], "simulated")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["mode"], "single")
        self.assertEqual(payload["data"]["metadata"]["preflight_summary"]["transport"], "udp")

    def test_read_live_uint16(self):
        fake_client = FakeFinsConnection("udp")
        fake_client.responses[(0x82, b"\x00d\x00", 1)] = fins_ok(b"\x124")
        with self._patch_fins(udp_clients=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5", "destination_node": 10, "source_node": 25}))
            payload = self.connector.read({"address": "DM100", "datatype": "uint16"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["value"], 0x1234)
        self.assertEqual(fake_client.read_calls[0], (0x82, b"\x00d\x00", 1))

    def test_read_live_float32(self):
        fake_client = FakeFinsConnection("udp")
        fake_client.responses[(0x82, b"\x00n\x00", 2)] = fins_ok(struct.pack(">f", 25.5))
        with self._patch_fins(udp_clients=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "DM110", "datatype": "float32", "engineering_unit": "°C"})

        self.assertEqual(payload["status"], "ok")
        self.assertAlmostEqual(payload["data"]["records"][0]["value"], 25.5, places=4)
        self.assertEqual(payload["data"]["records"][0]["engineering_unit"], "°C")

    def test_read_live_string(self):
        fake_client = FakeFinsConnection("udp")
        fake_client.responses[(0x82, b"\x00\xc8\x00", 4)] = fins_ok(b"TEST1234")
        with self._patch_fins(udp_clients=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "DM200", "datatype": "string", "count": 8})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], "TEST1234")

    def test_points_mode_groups_contiguous_reads(self):
        fake_client = FakeFinsConnection("udp")
        block = (321).to_bytes(2, byteorder="big") + struct.pack(">f", 12.5)
        fake_client.responses[(0x82, b"\x00d\x00", 3)] = fins_ok(block)
        with self._patch_fins(udp_clients=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({
                "points": [
                    {"name": "count_ok", "address": "DM100", "datatype": "uint16"},
                    {"name": "temp", "address": "DM101", "datatype": "float32", "engineering_unit": "°C"},
                ]
            })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["grouped_requests"], 1)
        self.assertEqual(len(fake_client.read_calls), 1)
        self.assertEqual([r["name"] for r in payload["data"]["records"]], ["count_ok", "temp"])
        self.assertEqual(payload["data"]["records"][0]["value"], 321)
        self.assertAlmostEqual(payload["data"]["records"][1]["value"], 12.5, places=4)

    def test_profile_mode_reads_points(self):
        fake_client = FakeFinsConnection("udp")
        fake_client.responses[(0x82, b"\x00d\x00", 2)] = fins_ok((123).to_bytes(2, byteorder="big") + (456).to_bytes(2, byteorder="big"))
        with self._patch_fins(udp_clients=[fake_client]):
            self.assertTrue(self.connector.connect({
                "host": "10.0.0.5",
                "profiles": {
                    "line_1": {
                        "domain": "production",
                        "points": [
                            {"name": "ok", "address": "DM100", "datatype": "uint16"},
                            {"name": "ng", "address": "DM101", "datatype": "uint16"}
                        ]
                    }
                }
            }))
            payload = self.connector.read({"profile": "line_1"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["metadata"]["profile"], "line_1")
        self.assertEqual([record["value"] for record in payload["data"]["records"]], [123, 456])

    def test_invalid_string_requires_count(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "DM200", "datatype": "string", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_discover_returns_honest_limitations(self):
        items = self.connector.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "support_scope")
        limitation = next(item for item in items if item["type"] == "limitations")
        self.assertIn("does not browse symbolic tags", limitation["items"][0])

    def test_reconnect_after_transient_read_failure(self):
        first_client = FakeFinsConnection("udp")
        first_client.fail_next_read = RuntimeError("socket reset")
        second_client = FakeFinsConnection("udp")
        second_client.responses[(0x82, b"\x00d\x00", 1)] = fins_ok((77).to_bytes(2, byteorder="big"))

        with self._patch_fins(udp_clients=[first_client, second_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5", "max_retries": 0}))
            payload = self.connector.read({"address": "DM100", "datatype": "uint16"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertTrue(first_client.closed)
        self.assertIs(self.connector.client, second_client)


if __name__ == "__main__":
    unittest.main()

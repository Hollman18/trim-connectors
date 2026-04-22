import struct
import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.siemens_s7.connector import SiemensS7Connector
from core.schema import validate_payload


class FakeInfo:
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


class FakeS7Client:
    def __init__(self, connect_results=None):
        self.connect_results = list(connect_results or [True])
        self.connected = False
        self.db_reads = []
        self.area_reads = []
        self.closed = False
        self.db_payloads = {}
        self.area_payloads = {}
        self.fail_next_db_read = None
        self.fail_next_area_read = None
        self.connection_type = None
        self.params = []

    def set_connection_type(self, value):
        self.connection_type = value

    def set_param(self, code, value):
        self.params.append((code, value))

    def connect(self, host, rack, slot, port):
        result = self.connect_results.pop(0) if self.connect_results else True
        if isinstance(result, Exception):
            raise result
        self.connected = bool(result)
        return result

    def disconnect(self):
        self.closed = True
        self.connected = False

    def get_connected(self):
        return self.connected

    def db_read(self, db_number, start, size):
        self.db_reads.append((db_number, start, size))
        if self.fail_next_db_read is not None:
            failure = self.fail_next_db_read
            self.fail_next_db_read = None
            raise failure
        return self.db_payloads[(db_number, start, size)]

    def read_area(self, area_code, db_number, start, size):
        self.area_reads.append((area_code, db_number, start, size))
        if self.fail_next_area_read is not None:
            failure = self.fail_next_area_read
            self.fail_next_area_read = None
            raise failure
        return self.area_payloads[(area_code, db_number, start, size)]

    def get_cpu_info(self):
        return FakeInfo(ModuleTypeName="CPU 1511", SerialNumber="ABC123")

    def get_cp_info(self):
        return FakeInfo(MaxPduLength=480)

    def get_order_code(self):
        return FakeInfo(Code="6ES7 TEST")


class FakeSnap7Module:
    def __init__(self, clients):
        self._clients = list(clients)
        self.client = types.SimpleNamespace(Client=self._make_client)

    def _make_client(self):
        if not self._clients:
            raise AssertionError("No fake snap7 clients left")
        return self._clients.pop(0)


class TestSiemensS7Connector(unittest.TestCase):
    def setUp(self):
        self.connector = SiemensS7Connector()

    def test_connect_dry_run(self):
        ok = self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["rack"], 0)
        self.assertEqual(self.connector.config["slot"], 1)

    def test_connect_live_uses_snap7_client(self):
        fake_client = FakeS7Client()
        fake_module = FakeSnap7Module([fake_client])

        with patch.dict(sys.modules, {"snap7": fake_module}):
            ok = self.connector.connect({"host": "10.0.0.5", "rack": 0, "slot": 1, "port": 102, "connection_type": 3})

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertIs(self.connector.client, fake_client)
        self.assertEqual(fake_client.connection_type, 3)
        self.assertEqual(self.connector._last_source["port"], 102)

    def test_connect_without_snap7_dependency_fails_cleanly(self):
        with patch.dict(sys.modules, {}, clear=False):
            ok = self.connector.connect({"host": "10.0.0.5"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_simple(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "DB1.DBD4", "datatype": "real", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["datatype"], "float32")
        self.assertEqual(payload["data"]["records"][0]["quality"], "simulated")
        self.assertEqual(payload["data"]["metadata"]["session"]["transport"], "s7comm_iso_on_tcp")
        self.assertEqual(payload["data"]["metadata"]["addressing"]["address"], "DB1.DBD4")

    def test_read_live_db_real(self):
        fake_client = FakeS7Client()
        fake_client.db_payloads[(1, 4, 4)] = struct.pack(">f", 12.5)
        fake_module = FakeSnap7Module([fake_client])
        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "DB1.DBD4", "datatype": "real"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        record = payload["data"]["records"][0]
        self.assertAlmostEqual(record["value"], 12.5, places=4)
        self.assertEqual(record["raw"], list(struct.pack(">f", 12.5)))
        self.assertEqual(fake_client.db_reads[0], (1, 4, 4))

    def test_read_live_bool_bit_address(self):
        fake_client = FakeS7Client()
        fake_client.db_payloads[(1, 0, 1)] = bytes([0b00000100])
        fake_module = FakeSnap7Module([fake_client])
        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "DB1.DBX0.2", "datatype": "bool"})

        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["data"]["records"][0]["value"])

    def test_points_mode_groups_contiguous_reads(self):
        fake_client = FakeS7Client()
        block = bytes([0b00000001]) + struct.pack(">f", 25.5) + (321).to_bytes(2, byteorder="big")
        fake_client.db_payloads[(1, 0, 7)] = block
        fake_module = FakeSnap7Module([fake_client])
        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({
                "points": [
                    {"name": "run", "address": "DB1.DBX0.0", "datatype": "bool"},
                    {"name": "temp", "address": "DB1.DBD1", "datatype": "real", "engineering_unit": "°C"},
                    {"name": "count_ok", "address": "DB1.DBW5", "datatype": "uint16"},
                ]
            })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["grouped_requests"], 1)
        self.assertEqual(len(fake_client.db_reads), 1)
        self.assertEqual([record["name"] for record in payload["data"]["records"]], ["run", "temp", "count_ok"])
        self.assertAlmostEqual(payload["data"]["records"][1]["value"], 25.5, places=4)
        self.assertEqual(payload["data"]["records"][2]["value"], 321)

    def test_profile_mode_reads_points(self):
        fake_client = FakeS7Client()
        fake_client.db_payloads[(1, 0, 5)] = bytes([0b00000001]) + struct.pack(">f", 20.0)
        fake_module = FakeSnap7Module([fake_client])
        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({
                "host": "10.0.0.5",
                "profiles": {
                    "line_1": {
                        "domain": "production",
                        "points": [
                            {"name": "run", "address": "DB1.DBX0.0", "datatype": "bool"},
                            {"name": "temp", "address": "DB1.DBD1", "datatype": "real"}
                        ]
                    }
                }
            }))
            payload = self.connector.read({"profile": "line_1"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["metadata"]["profile"], "line_1")

    def test_string_s7_decode(self):
        fake_client = FakeS7Client()
        fake_client.db_payloads[(1, 20, 7)] = bytes([5, 4]) + b"TEST" + bytes([0])
        fake_module = FakeSnap7Module([fake_client])
        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "DB1.DBB20", "datatype": "string", "string_format": "s7", "count": 5})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], "TEST")

    def test_invalid_string_requires_count(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "DB1.DBB20", "datatype": "string", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_invalid_address_returns_config_error(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "XYZ", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_test_live_returns_identity_metadata(self):
        fake_client = FakeS7Client()
        fake_module = FakeSnap7Module([fake_client])
        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.test()

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")
        self.assertEqual(payload["data"]["metadata"]["cpu_info"]["ModuleTypeName"], "CPU 1511")
        self.assertEqual(payload["data"]["metadata"]["session"]["rack"], 0)

    def test_discover_returns_honest_limitations(self):
        items = self.connector.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "support_scope")
        limitation = next(item for item in items if item["type"] == "limitations")
        self.assertIn("does not browse symbolic tags", limitation["items"][0])

    def test_reconnect_after_transient_read_failure(self):
        first_client = FakeS7Client()
        first_client.db_payloads[(1, 4, 4)] = struct.pack(">f", 99.5)
        first_client.fail_next_db_read = RuntimeError("socket reset")
        second_client = FakeS7Client()
        second_client.db_payloads[(1, 4, 4)] = struct.pack(">f", 99.5)
        fake_module = FakeSnap7Module([first_client, second_client])

        with patch.dict(sys.modules, {"snap7": fake_module}):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5", "max_retries": 0}))
            payload = self.connector.read({"address": "DB1.DBD4", "datatype": "real"})

        self.assertEqual(payload["status"], "ok")
        self.assertAlmostEqual(payload["data"]["records"][0]["value"], 99.5, places=4)
        self.assertTrue(first_client.closed)
        self.assertIs(self.connector.client, second_client)


if __name__ == "__main__":
    unittest.main()

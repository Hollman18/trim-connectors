import struct
import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.mitsubishi_melsec.connector import MitsubishiMelsecConnector
from core.schema import validate_payload


class FakeMcClient:
    def __init__(self, frame_type, plctype="Q"):
        self.frame_type = frame_type
        self.plctype = plctype
        self.closed = False
        self.connected = False
        self.connect_calls = []
        self.word_reads = []
        self.bit_reads = []
        self.word_responses = {}
        self.bit_responses = {}
        self.fail_next_word_read = None
        self.fail_next_bit_read = None
        self.access_options = {}
        self.subheaderserial = None
        self.cpu_info = (f"CPU-{frame_type.upper()}", 4660)

    def set_subheaderserial(self, value):
        self.subheaderserial = value

    def setaccessopt(self, **kwargs):
        self.access_options = dict(kwargs)

    def connect(self, host, port):
        self.connect_calls.append((host, port))
        self.connected = True
        return True

    def close(self):
        self.closed = True
        self.connected = False

    def batchread_wordunits(self, headdevice, readsize):
        self.word_reads.append((headdevice, readsize))
        if self.fail_next_word_read is not None:
            failure = self.fail_next_word_read
            self.fail_next_word_read = None
            raise failure
        return list(self.word_responses[(headdevice, readsize)])

    def batchread_bitunits(self, headdevice, readsize):
        self.bit_reads.append((headdevice, readsize))
        if self.fail_next_bit_read is not None:
            failure = self.fail_next_bit_read
            self.fail_next_bit_read = None
            raise failure
        return list(self.bit_responses[(headdevice, readsize)])

    def read_cputype(self):
        return self.cpu_info


class FakePymcprotocolModule:
    def __init__(self, clients3e=None, clients4e=None):
        self._clients3e = list(clients3e or [])
        self._clients4e = list(clients4e or [])

    def Type3E(self, plctype="Q"):
        if not self._clients3e:
            raise AssertionError("No fake Type3E clients left")
        client = self._clients3e.pop(0)
        client.plctype = plctype
        return client

    def Type4E(self, plctype="Q"):
        if not self._clients4e:
            raise AssertionError("No fake Type4E clients left")
        client = self._clients4e.pop(0)
        client.plctype = plctype
        return client


def words_from_float32(value):
    payload = struct.pack("<f", value)
    return [int.from_bytes(payload[0:2], "little"), int.from_bytes(payload[2:4], "little")]


class TestMitsubishiMelsecConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MitsubishiMelsecConnector()

    def _patch_pymcprotocol(self, *, clients3e=None, clients4e=None):
        fake_module = FakePymcprotocolModule(clients3e=clients3e, clients4e=clients4e)
        return patch.dict(sys.modules, {"pymcprotocol": fake_module})

    def test_connect_dry_run(self):
        ok = self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["frame_type"], "3e")
        self.assertEqual(self.connector.config["commtype"], "binary")

    def test_connect_live_3e_sets_access_options(self):
        fake_client = FakeMcClient("3e")
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            ok = self.connector.connect({
                "host": "10.0.0.5",
                "frame_type": "3e",
                "plctype": "L",
                "network": 2,
                "pc": 10,
                "dest_moduleio": 2048,
                "dest_modulesta": 3,
                "timer_sec": 7,
            })

        self.assertTrue(ok)
        self.assertEqual(fake_client.connect_calls[0], ("10.0.0.5", 1025))
        self.assertEqual(fake_client.access_options["network"], 2)
        self.assertEqual(fake_client.access_options["pc"], 10)
        self.assertEqual(fake_client.access_options["dest_moduleio"], 2048)
        self.assertEqual(fake_client.access_options["dest_modulesta"], 3)
        self.assertEqual(fake_client.access_options["timer_sec"], 7)
        self.assertEqual(fake_client.plctype, "L")

    def test_connect_live_4e_sets_subheaderserial(self):
        fake_client = FakeMcClient("4e")
        with self._patch_pymcprotocol(clients4e=[fake_client]):
            ok = self.connector.connect({
                "host": "10.0.0.6",
                "frame_type": "4e",
                "subheaderserial": 33,
            })

        self.assertTrue(ok)
        self.assertEqual(fake_client.subheaderserial, 33)

    def test_connect_without_dependency_fails_cleanly(self):
        with patch.dict(sys.modules, {}, clear=False):
            ok = self.connector.connect({"host": "10.0.0.5"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_simple(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "D100", "datatype": "uint16", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["datatype"], "uint16")
        self.assertEqual(payload["data"]["records"][0]["quality"], "simulated")
        self.assertEqual(payload["data"]["metadata"]["session"]["transport"], "mitsubishi_mc_protocol_tcp")
        self.assertEqual(payload["data"]["metadata"]["addressing"]["address"], "D100")

    def test_read_live_uint16(self):
        fake_client = FakeMcClient("3e")
        fake_client.word_responses[("D100", 1)] = [0x1234]
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "D100", "datatype": "uint16"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["value"], 0x1234)
        self.assertEqual(fake_client.word_reads[0], ("D100", 1))

    def test_read_live_float32(self):
        fake_client = FakeMcClient("3e")
        fake_client.word_responses[("D110", 2)] = words_from_float32(25.5)
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "D110", "datatype": "float32", "engineering_unit": "°C"})

        self.assertEqual(payload["status"], "ok")
        self.assertAlmostEqual(payload["data"]["records"][0]["value"], 25.5, places=4)
        self.assertEqual(payload["data"]["records"][0]["engineering_unit"], "°C")

    def test_read_live_string(self):
        fake_client = FakeMcClient("3e")
        fake_client.word_responses[("D200", 4)] = [0x4554, 0x5453, 0x3231, 0x3433]
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "D200", "datatype": "string", "count": 8})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], "TEST1234")

    def test_read_live_bit_device(self):
        fake_client = FakeMcClient("3e")
        fake_client.bit_responses[("M100", 1)] = [1]
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "M100", "datatype": "bool"})

        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["data"]["records"][0]["value"])
        self.assertEqual(fake_client.bit_reads[0], ("M100", 1))

    def test_read_live_word_bit_mask(self):
        fake_client = FakeMcClient("3e")
        fake_client.word_responses[("D300", 1)] = [0b1000]
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({"address": "D300.3", "datatype": "bool"})

        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["data"]["records"][0]["value"])

    def test_points_mode_groups_contiguous_word_reads(self):
        fake_client = FakeMcClient("3e")
        fake_client.word_responses[("D100", 3)] = [321, *words_from_float32(12.5)]
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
            payload = self.connector.read({
                "points": [
                    {"name": "count_ok", "address": "D100", "datatype": "uint16"},
                    {"name": "temp", "address": "D101", "datatype": "float32", "engineering_unit": "°C"},
                ]
            })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["grouped_requests"], 1)
        self.assertEqual(len(fake_client.word_reads), 1)
        self.assertEqual([r["name"] for r in payload["data"]["records"]], ["count_ok", "temp"])
        self.assertEqual(payload["data"]["records"][0]["value"], 321)
        self.assertAlmostEqual(payload["data"]["records"][1]["value"], 12.5, places=4)

    def test_profile_mode_reads_points(self):
        fake_client = FakeMcClient("3e")
        fake_client.word_responses[("D100", 2)] = [123, 456]
        with self._patch_pymcprotocol(clients3e=[fake_client]):
            self.assertTrue(self.connector.connect({
                "host": "10.0.0.5",
                "profiles": {
                    "line_1": {
                        "domain": "production",
                        "points": [
                            {"name": "ok", "address": "D100", "datatype": "uint16"},
                            {"name": "ng", "address": "D101", "datatype": "uint16"}
                        ]
                    }
                }
            }))
            payload = self.connector.read({"profile": "line_1"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["metadata"]["profile"], "line_1")
        self.assertEqual(payload["data"]["metadata"]["session"]["frame_type"], "3e")
        self.assertEqual([record["value"] for record in payload["data"]["records"]], [123, 456])

    def test_invalid_string_requires_count(self):
        self.connector.connect({"host": "127.0.0.1", "dry_run": True})
        payload = self.connector.read({"address": "D200", "datatype": "string", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_discover_returns_honest_limitations(self):
        items = self.connector.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "support_scope")
        limitation = next(item for item in items if item["type"] == "limitations")
        joined = " | ".join(limitation["items"])
        self.assertIn("semantic", joined)
        self.assertIn("Write operations are intentionally not implemented", joined)

    def test_reconnect_after_transient_read_failure(self):
        first_client = FakeMcClient("3e")
        first_client.fail_next_word_read = RuntimeError("socket reset")
        second_client = FakeMcClient("3e")
        second_client.word_responses[("D100", 1)] = [77]

        with self._patch_pymcprotocol(clients3e=[first_client, second_client]):
            self.assertTrue(self.connector.connect({"host": "10.0.0.5", "max_retries": 0}))
            payload = self.connector.read({"address": "D100", "datatype": "uint16"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertTrue(first_client.closed)
        self.assertIs(self.connector.client, second_client)


if __name__ == "__main__":
    unittest.main()

import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.modbus_tcp.connector import ModbusTCPConnector


class FakeResponse:
    def __init__(self, *, registers=None, bits=None, error=False, exception_code=None):
        self.registers = registers
        self.bits = bits
        self._error = error
        self.exception_code = exception_code

    def isError(self):
        return self._error


class FakeClient:
    def __init__(self, connect_results=None, responses=None):
        self.connect_results = list(connect_results or [True])
        self.responses = list(responses or [])
        self.closed = False
        self.calls = []

    def connect(self):
        if self.connect_results:
            result = self.connect_results.pop(0)
        else:
            result = True
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True

    def _next(self, method_name, kwargs):
        self.calls.append((method_name, kwargs))
        if not self.responses:
            raise AssertionError(f"No fake response queued for {method_name}")
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def read_holding_registers(self, **kwargs):
        return self._next("read_holding_registers", kwargs)

    def read_input_registers(self, **kwargs):
        return self._next("read_input_registers", kwargs)

    def read_coils(self, **kwargs):
        return self._next("read_coils", kwargs)

    def read_discrete_inputs(self, **kwargs):
        return self._next("read_discrete_inputs", kwargs)


class TestModbusTCPConnector(unittest.TestCase):
    def setUp(self):
        self.c = ModbusTCPConnector()
        self.c.connect({"host": "127.0.0.1", "port": 502, "unit": 1, "dry_run": True})

    def test_connect_dry_run(self):
        self.assertTrue(self.c.connected)

    def test_read_holding_dry_run(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": 0, "count": 3, "unit": 1})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["mode"], "single")
        self.assertEqual(payload["data"]["metadata"]["preflight_summary"]["transport"], "tcp")

    def test_read_coils_dry_run(self):
        payload = self.c.read({"dry_run": True, "function": "coil", "address": 0, "count": 4, "unit": 1})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 4)
        self.assertTrue(all(isinstance(r["value"], bool) for r in payload["data"]["records"]))

    def test_invalid_function(self):
        payload = self.c.read({"dry_run": True, "function": "invalid", "address": 0, "count": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_invalid_count_for_registers(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": 0, "count": 999})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_invalid_count_for_coils_can_use_extended_modbus_limit(self):
        payload = self.c.read({"dry_run": True, "function": "coil", "address": 0, "count": 126})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 126)

    def test_invalid_address(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": -1, "count": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_discover(self):
        items = self.c.discover()
        self.assertTrue(items)
        self.assertGreaterEqual(len(items), 7)
        self.assertEqual(items[0]["function"], "holding")
        self.assertIn("float64", items[0]["supported_datatypes"])
        self.assertIn("string", items[0]["supported_datatypes"])

    def test_connect_validates_ranges(self):
        c = ModbusTCPConnector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "port": 70000}))
        self.assertFalse(c.connected)

    def test_connect_live_uses_pymodbus_client(self):
        fake_client = FakeClient(connect_results=[True])
        fake_module = types.SimpleNamespace(ModbusTcpClient=lambda **kwargs: fake_client)

        with patch.dict(sys.modules, {"pymodbus.client": fake_module}):
            c = ModbusTCPConnector()
            ok = c.connect({"host": "10.0.0.5", "port": 1502, "unit": 3})

        self.assertTrue(ok)
        self.assertTrue(c.connected)
        self.assertIs(c.client, fake_client)
        self.assertEqual(c._last_source["port"], 1502)
        self.assertEqual(c._last_source["unit"], 3)

    def test_live_read_holding_uses_slave_or_device_id_signature(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[11, 12, 13])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 7, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 5, "count": 3, "unit": 7})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual([r["value"] for r in payload["data"]["records"]], [11, 12, 13])
        method_name, kwargs = fake_client.calls[0]
        self.assertEqual(method_name, "read_holding_registers")
        self.assertIn("slave", kwargs)
        self.assertEqual(kwargs["slave"], 7)

    def test_live_read_trims_padded_coil_bits(self):
        fake_client = FakeClient(responses=[FakeResponse(bits=[True, False, True, False, False, False, False, False])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "coil", "address": 0, "count": 3, "unit": 1})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual([r["value"] for r in payload["data"]["records"]], [True, False, True])

    def test_live_read_protocol_exception_returns_structured_error(self):
        fake_client = FakeClient(responses=[FakeResponse(error=True, exception_code=2)])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 0, "count": 1, "unit": 1})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")
        self.assertEqual(payload["error"]["details"]["exception_code"], 2)

    def test_one_based_addressing_normalizes_wire_address(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[21, 22])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "address_base": "one", "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 40001, "count": 2, "unit": 1})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual([r["address"] for r in payload["data"]["records"]], [40001, 40002])
        self.assertEqual(payload["data"]["metadata"]["address_base"], "one")
        self.assertEqual(payload["data"]["metadata"]["wire_address"], 40000)
        method_name, kwargs = fake_client.calls[0]
        self.assertEqual(method_name, "read_holding_registers")
        self.assertEqual(kwargs["address"], 40000)

    def test_one_based_address_zero_is_rejected(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": 0, "count": 1, "address_base": "one"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_live_read_reconnects_after_failure(self):
        first_client = FakeClient(responses=[RuntimeError("socket reset")])
        second_client = FakeClient(connect_results=[True], responses=[FakeResponse(registers=[77])])
        clients = [first_client, second_client]

        def fake_factory(**kwargs):
            return clients.pop(0)

        fake_module = types.SimpleNamespace(ModbusTcpClient=fake_factory)
        c = ModbusTCPConnector()
        with patch.dict(sys.modules, {"pymodbus.client": fake_module}):
            self.assertTrue(c.connect({"host": "10.0.0.8", "port": 502, "unit": 1}))
            payload = c.read({"function": "holding", "address": 9, "count": 1, "unit": 1})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertTrue(first_client.closed)
        self.assertIs(c.client, second_client)

    def test_missing_client_method_returns_structured_error(self):
        class IncompleteClient:
            def close(self):
                return None

        self.c.connected = True
        self.c.client = IncompleteClient()
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 0, "count": 1, "unit": 1})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_test_reports_live_or_dry_run_mode(self):
        payload = self.c.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")

    def test_single_point_float32_with_scale_offset_and_endianness(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[0x0000, 0x2041])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "little", "word_order": "little"}

        payload = self.c.read(
            {
                "function": "holding",
                "address": 100,
                "unit": 1,
                "datatype": "float32",
                "byte_order": "little",
                "word_order": "little",
                "scale": 2,
                "offset": 1,
                "engineering_unit": "bar",
            }
        )

        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["raw"], [0x0000, 0x2041])
        self.assertAlmostEqual(record["decoded"], 21.0, places=4)
        self.assertEqual(record["quality"], "good")
        self.assertEqual(record["engineering_unit"], "bar")
        self.assertEqual(payload["data"]["metadata"]["datatype"], "float32")

    def test_uint64_decode(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[0x1122, 0x3344, 0x5566, 0x7788])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 0, "unit": 1, "datatype": "uint64"})

        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["raw"], [0x1122, 0x3344, 0x5566, 0x7788])
        self.assertEqual(record["decoded"], 0x1122334455667788)

    def test_float64_decode(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[0x4059, 0x0000, 0x0000, 0x0000])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 20, "unit": 1, "datatype": "float64"})

        self.assertEqual(payload["status"], "ok")
        self.assertAlmostEqual(payload["data"]["records"][0]["decoded"], 100.0, places=6)

    def test_string_decode_with_explicit_count(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[0x4142, 0x4344, 0x4500])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big"}

        payload = self.c.read({"function": "holding", "address": 40, "unit": 1, "datatype": "string", "count": 3})

        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["decoded"], "ABCDE")
        self.assertEqual(record["string_encoding"], "ascii")

    def test_string_requires_explicit_count(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": 40, "datatype": "string"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_invalid_datatype_count_pair_is_rejected(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": 0, "datatype": "float32", "count": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_points_mode_groups_contiguous_reads(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[100, 200, 0x42C8, 0x0000])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big", "profiles": {}}

        payload = self.c.read(
            {
                "points": [
                    {"name": "speed", "function": "holding", "address": 10, "datatype": "uint16", "engineering_unit": "rpm"},
                    {"name": "temp", "function": "holding", "address": 11, "datatype": "int16", "scale": 0.1, "engineering_unit": "°C"},
                    {"name": "flow", "function": "holding", "address": 12, "datatype": "float32", "engineering_unit": "m3/h"},
                ]
            }
        )

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["grouped_requests"], 1)
        self.assertEqual(len(fake_client.calls), 1)
        names = [record["name"] for record in payload["data"]["records"]]
        self.assertEqual(names, ["speed", "temp", "flow"])
        self.assertEqual(payload["data"]["records"][0]["decoded"], 100)
        self.assertEqual(payload["data"]["records"][1]["decoded"], 20.0)
        self.assertAlmostEqual(payload["data"]["records"][2]["decoded"], 100.0, places=4)

    def test_points_mode_supports_numeric_flags_and_bitmask(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[0b1011])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big", "profiles": {}}

        payload = self.c.read(
            {
                "points": [
                    {
                        "name": "status_word",
                        "function": "holding",
                        "address": 50,
                        "datatype": "uint16",
                        "bitmask": 0b0010,
                        "flags": [
                            {"name": "run", "bit": 0},
                            {"name": "fault", "bit": 1},
                            {"name": "ready", "bit": 3},
                        ],
                    }
                ]
            }
        )

        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["decoded"], 11)
        self.assertTrue(record["mask_match"])
        self.assertEqual(record["masked_value"], 0b0010)
        self.assertEqual(record["flags"], {"run": True, "fault": True, "ready": True})
        self.assertEqual(record["active_flags"], ["run", "fault", "ready"])

    def test_bool_rejects_bitmask_and_flags(self):
        payload = self.c.read({"dry_run": True, "function": "coil", "address": 0, "datatype": "bool", "bitmask": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_profile_mode_uses_configured_points(self):
        fake_client = FakeClient(responses=[FakeResponse(registers=[321, 654])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {
            "unit": 5,
            "port": 502,
            "byte_order": "big",
            "word_order": "big",
            "profiles": {
                "line_a": {
                    "name": "line_a",
                    "defaults": {"unit": 5, "address_base": "zero", "byte_order": "big", "word_order": "big", "domain": "production"},
                    "points": [
                        {"name": "count_ok", "function": "holding", "address": 30, "datatype": "uint16"},
                        {"name": "count_ng", "function": "holding", "address": 31, "datatype": "uint16"},
                    ],
                }
            },
        }

        payload = self.c.read({"profile": "line_a"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "line_a")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual([record["decoded"] for record in payload["data"]["records"]], [321, 654])

    def test_unknown_profile_returns_config_error(self):
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big", "profiles": {}}
        payload = self.c.read({"profile": "missing"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_bit_points_decode_as_bool(self):
        fake_client = FakeClient(responses=[FakeResponse(bits=[True, False])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {"unit": 1, "port": 502, "byte_order": "big", "word_order": "big", "profiles": {}}

        payload = self.c.read(
            {
                "points": [
                    {"name": "run_fb", "function": "coil", "address": 0, "datatype": "bool"},
                    {"name": "alarm", "function": "coil", "address": 1, "datatype": "bool"},
                ]
            }
        )

        self.assertEqual(payload["status"], "ok")
        self.assertEqual([record["decoded"] for record in payload["data"]["records"]], [True, False])
        self.assertTrue(all(record["raw"] in {True, False} for record in payload["data"]["records"]))


if __name__ == "__main__":
    unittest.main()

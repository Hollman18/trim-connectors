import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.modbus_rtu.connector import ModbusRtuConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, *, registers=None, bits=None, error=False, exception_code=None):
        self.registers = registers
        self.bits = bits
        self._error = error
        self.exception_code = exception_code

    def isError(self):
        return self._error


class FakeSerialClient:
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


class TestModbusRTUConnector(unittest.TestCase):
    def setUp(self):
        self.c = ModbusRtuConnector()
        self.c.connect({"port": "/dev/ttyUSB0", "unit": 1, "dry_run": True})

    def test_connect_dry_run(self):
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c._last_source["port"], "/dev/ttyUSB0")

    def test_connect_requires_port(self):
        c = ModbusRtuConnector()
        self.assertFalse(c.connect({"dry_run": True}))
        self.assertFalse(c.connected)

    def test_connect_rejects_invalid_parity(self):
        c = ModbusRtuConnector()
        self.assertFalse(c.connect({"port": "/dev/ttyUSB0", "parity": "bad"}))

    def test_connect_live_uses_pymodbus_serial_client(self):
        fake_client = FakeSerialClient(connect_results=[True])
        fake_module = types.SimpleNamespace(ModbusSerialClient=lambda **kwargs: fake_client)

        with patch.dict(sys.modules, {"pymodbus.client": fake_module}):
            c = ModbusRtuConnector()
            ok = c.connect({
                "port": "/dev/ttyUSB1",
                "unit": 3,
                "baudrate": 19200,
                "bytesize": 8,
                "parity": "E",
                "stopbits": 1,
            })

        self.assertTrue(ok)
        self.assertTrue(c.connected)
        self.assertIs(c.client, fake_client)
        self.assertEqual(c._last_source["baudrate"], 19200)
        self.assertEqual(c._last_source["parity"], "E")

    def test_test_reports_dry_run_mode(self):
        payload = self.c.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")
        validate_payload(payload)

    def test_read_holding_dry_run(self):
        payload = self.c.read({"dry_run": True, "function": "holding", "address": 0, "count": 3, "unit": 1})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual(payload["data"]["metadata"]["serial_port"], "/dev/ttyUSB0")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["mode"], "single")
        self.assertEqual(payload["data"]["metadata"]["preflight_summary"]["transport"], "serial_rtu")
        validate_payload(payload)

    def test_read_float32_with_scale_offset(self):
        fake_client = FakeSerialClient(responses=[FakeResponse(registers=[0x0000, 0x2041])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {
            "port": "/dev/ttyUSB0",
            "serial_url": "/dev/ttyUSB0",
            "unit": 1,
            "baudrate": 9600,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 1,
            "byte_order": "little",
            "word_order": "little",
            "profiles": {},
        }

        payload = self.c.read({
            "function": "holding",
            "address": 100,
            "unit": 1,
            "datatype": "float32",
            "byte_order": "little",
            "word_order": "little",
            "scale": 2,
            "offset": 1,
            "engineering_unit": "bar",
        })

        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertAlmostEqual(record["decoded"], 21.0, places=4)
        self.assertEqual(record["engineering_unit"], "bar")
        validate_payload(payload)

    def test_points_mode_groups_contiguous_reads(self):
        fake_client = FakeSerialClient(responses=[FakeResponse(registers=[100, 200, 0x42C8, 0x0000])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {
            "port": "/dev/ttyUSB0",
            "serial_url": "/dev/ttyUSB0",
            "unit": 1,
            "baudrate": 9600,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 1,
            "byte_order": "big",
            "word_order": "big",
            "profiles": {},
        }

        payload = self.c.read({
            "points": [
                {"name": "speed", "function": "holding", "address": 10, "datatype": "uint16", "engineering_unit": "rpm"},
                {"name": "temp", "function": "holding", "address": 11, "datatype": "int16", "scale": 0.1, "engineering_unit": "C"},
                {"name": "flow", "function": "holding", "address": 12, "datatype": "float32", "engineering_unit": "m3/h"},
            ]
        })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["grouped_requests"], 1)
        self.assertEqual(len(fake_client.calls), 1)
        self.assertEqual([r["name"] for r in payload["data"]["records"]], ["speed", "temp", "flow"])
        self.assertEqual(payload["data"]["records"][0]["decoded"], 100)
        self.assertEqual(payload["data"]["records"][1]["decoded"], 20.0)
        self.assertAlmostEqual(payload["data"]["records"][2]["decoded"], 100.0, places=4)

    def test_profile_mode_uses_configured_points(self):
        fake_client = FakeSerialClient(responses=[FakeResponse(registers=[321, 654])])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {
            "port": "/dev/ttyUSB0",
            "serial_url": "/dev/ttyUSB0",
            "unit": 5,
            "baudrate": 19200,
            "bytesize": 8,
            "parity": "E",
            "stopbits": 1,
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

    def test_protocol_exception_returns_structured_error(self):
        fake_client = FakeSerialClient(responses=[FakeResponse(error=True, exception_code=2)])
        self.c.connected = True
        self.c.client = fake_client
        self.c._config = {
            "port": "/dev/ttyUSB0",
            "serial_url": "/dev/ttyUSB0",
            "unit": 1,
            "baudrate": 9600,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 1,
            "byte_order": "big",
            "word_order": "big",
        }

        payload = self.c.read({"function": "holding", "address": 0, "count": 1, "unit": 1})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")
        self.assertEqual(payload["error"]["details"]["exception_code"], 2)

    def test_read_reconnects_after_transient_failure(self):
        first_client = FakeSerialClient(responses=[RuntimeError("socket reset")])
        second_client = FakeSerialClient(connect_results=[True], responses=[FakeResponse(registers=[77])])
        clients = [first_client, second_client]

        def fake_factory(**kwargs):
            return clients.pop(0)

        fake_module = types.SimpleNamespace(ModbusSerialClient=fake_factory)
        c = ModbusRtuConnector()
        with patch.dict(sys.modules, {"pymodbus.client": fake_module}):
            self.assertTrue(c.connect({"port": "/dev/ttyUSB2", "unit": 1}))
            payload = c.read({"function": "holding", "address": 9, "count": 1, "unit": 1})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertTrue(first_client.closed)
        self.assertIs(c.client, second_client)

    def test_discover_returns_transport_summary(self):
        items = self.c.discover()
        self.assertTrue(items)
        self.assertEqual(items[0]["type"], "transport")
        self.assertEqual(items[0]["mode"], "serial_rtu")
        self.assertIn("float64", items[1]["supported_datatypes"])


if __name__ == "__main__":
    unittest.main()

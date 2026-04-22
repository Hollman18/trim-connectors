import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from connectors.plc.abb_ac500.connector import AbbAc500Connector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, *, registers=None, bits=None, error=False, exception_code=None):
        self.registers = registers
        self.bits = bits
        self._error = error
        self.exception_code = exception_code

    def isError(self):
        return self._error


class FakeClient:
    def __init__(self, host=None, port=None, timeout=None, connect_results=None, responses=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.connect_results = list(connect_results or [True])
        self.responses = list(responses or [])
        self.closed = False
        self.calls = []

    def connect(self):
        return self.connect_results.pop(0) if self.connect_results else True

    def close(self):
        self.closed = True

    def _next(self, method_name, kwargs):
        self.calls.append((method_name, kwargs))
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


class TestAbbAc500Connector(unittest.TestCase):
    def setUp(self):
        self.connector = AbbAc500Connector()

    def _catalog_csv(self) -> str:
        handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        handle.write("name,tag,address,function,datatype,engineering_unit,controller,area,description,domain\n")
        handle.write("motor_speed,MOTOR_SPEED,100,holding,float32,rpm,CPU1,LineA,Motor speed,production\n")
        handle.write("run_fb,RUN_FB,200,coil,bool,,CPU1,LineA,Run feedback,production\n")
        handle.flush()
        handle.close()
        self.addCleanup(lambda: Path(handle.name).unlink(missing_ok=True))
        return handle.name

    def test_connect_dry_run_with_catalog(self):
        catalog = self._catalog_csv()
        ok = self.connector.connect({"host": "10.0.0.5", "dry_run": True, "register_catalog_path": catalog})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(len(self.connector._catalog), 2)

    def test_connect_live_uses_modbus_client(self):
        client = FakeClient(connect_results=[True])
        self.connector._build_client = lambda config: client
        ok = self.connector.connect({"host": "10.0.0.5", "port": 1502, "unit": 3})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertIs(self.connector.client, client)

    def test_read_single_dry_run_by_address(self):
        self.connector.connect({"host": "10.0.0.5", "dry_run": True})
        payload = self.connector.read({"dry_run": True, "function": "holding", "address": 0, "count": 2})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["mode"], "single")

    def test_read_dry_run_by_catalog_tag(self):
        catalog = self._catalog_csv()
        self.connector.connect({"host": "10.0.0.5", "dry_run": True, "register_catalog_path": catalog})
        payload = self.connector.read({"dry_run": True, "tag": "MOTOR_SPEED"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["controller"], "CPU1")
        self.assertEqual(payload["data"]["records"][0]["domain"], "production")

    def test_read_live_float32_from_catalog(self):
        catalog = self._catalog_csv()
        client = FakeClient(responses=[FakeResponse(registers=[0x42C8, 0x0000])])
        self.connector._build_client = lambda config: client
        self.assertTrue(self.connector.connect({"host": "10.0.0.5", "register_catalog_path": catalog}))
        payload = self.connector.read({"tag": "MOTOR_SPEED"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertAlmostEqual(payload["data"]["records"][0]["decoded"], 100.0, places=4)

    def test_profile_points_mode_groups_requests(self):
        client = FakeClient(responses=[FakeResponse(registers=[321, 654])])
        self.connector._build_client = lambda config: client
        self.assertTrue(self.connector.connect({
            "host": "10.0.0.5",
            "profiles": {
                "line_a": {
                    "domain": "production",
                    "points": [
                        {"name": "ok_count", "function": "holding", "address": 30, "datatype": "uint16"},
                        {"name": "ng_count", "function": "holding", "address": 31, "datatype": "uint16"},
                    ]
                }
            }
        }))
        payload = self.connector.read({"profile": "line_a"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["grouped_requests"], 1)
        self.assertEqual([r["decoded"] for r in payload["data"]["records"]], [321, 654])

    def test_partial_when_one_group_fails(self):
        client = FakeClient(responses=[FakeResponse(registers=[11]), RuntimeError("boom")])
        self.connector._build_client = lambda config: client
        self.assertTrue(self.connector.connect({"host": "10.0.0.5"}))
        payload = self.connector.read({
            "points": [
                {"name": "a", "function": "holding", "address": 0, "datatype": "uint16"},
                {"name": "b", "function": "holding", "address": 10, "datatype": "uint16"},
            ]
        })
        validate_payload(payload)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_discover_exposes_catalog_preview(self):
        catalog = self._catalog_csv()
        self.connector.connect({"host": "10.0.0.5", "dry_run": True, "register_catalog_path": catalog})
        items = self.connector.discover()
        catalog_item = [item for item in items if item.get("type") == "catalog_preview"][0]
        self.assertEqual(catalog_item["count"], 2)


if __name__ == "__main__":
    unittest.main()

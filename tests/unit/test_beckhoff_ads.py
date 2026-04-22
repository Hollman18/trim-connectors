import json
import tempfile
import unittest
from pathlib import Path

from connectors.plc.beckhoff_ads.connector import BeckhoffAdsConnector
from core.schema import validate_payload


class FakeSymbol:
    def __init__(self, name, symtype="BOOL", comment="", index_group=16448, index_offset=0):
        self.name = name
        self.symtype = symtype
        self.comment = comment
        self.index_group = index_group
        self.index_offset = index_offset


class FakeConnection:
    def __init__(self, ams_net_id, ams_port, host=None):
        self.ams_net_id = ams_net_id
        self.ams_port = ams_port
        self.host = host
        self.timeout_ms = None
        self.is_open = False
        self.symbol_values = {
            "MAIN.bPumpRun": True,
            "MAIN.rTankLevel": 42.5,
        }
        self.symbols = {
            "MAIN.bPumpRun": FakeSymbol("MAIN.bPumpRun", "BOOL", "Pump running", 16448, 0),
            "MAIN.rTankLevel": FakeSymbol("MAIN.rTankLevel", "REAL", "Tank level", 16448, 4),
        }
        self.raw_values = {
            (16448, 0, "PLCTYPE_INT"): 7,
        }

    def set_timeout(self, value):
        self.timeout_ms = value

    def open(self):
        self.is_open = True
        return True

    def close(self):
        self.is_open = False

    def read_state(self):
        return ("RUN", 5)

    def read_device_info(self):
        return ("TwinCAT Runtime", "3.1.4024")

    def read_by_name(self, name, plc_type=None):
        if name == "MAIN.Bad":
            raise RuntimeError("symbol missing")
        return self.symbol_values[name]

    def read(self, index_group, index_offset, plc_type):
        key = (index_group, index_offset, getattr(plc_type, "__name__", str(plc_type)))
        if key not in self.raw_values:
            raise RuntimeError("raw target missing")
        return self.raw_values[key]

    def get_symbol(self, name):
        return self.symbols[name]

    def get_all_symbols(self):
        return list(self.symbols.values())


class FakePyads:
    class _Type:
        def __init__(self, name):
            self.__name__ = name

    PLCTYPE_BOOL = _Type("PLCTYPE_BOOL")
    PLCTYPE_REAL = _Type("PLCTYPE_REAL")
    PLCTYPE_INT = _Type("PLCTYPE_INT")
    Connection = FakeConnection

    def __init__(self):
        self.calls = []

    def open_port(self):
        self.calls.append(("open_port",))
        return 1

    def close_port(self):
        self.calls.append(("close_port",))

    def set_local_address(self, value):
        self.calls.append(("set_local_address", value))

    def add_route(self, ams_net_id, host):
        self.calls.append(("add_route", ams_net_id, host))

    def add_route_to_plc(self, sending_net_id, adding_host_name, ip_address, username, password, route_name=None):
        self.calls.append(("add_route_to_plc", sending_net_id, adding_host_name, ip_address, username, password, route_name))
        return True

    def PLCTYPE_ARR_INT(self, n):
        return self._Type(f"PLCTYPE_ARR_INT[{n}]")


class TestBeckhoffAdsConnector(unittest.TestCase):
    def setUp(self):
        self.connector = BeckhoffAdsConnector()
        self.fake_pyads = FakePyads()
        self.connector.pyads_module = self.fake_pyads

    def _write_catalog_csv(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        handle.write("symbol,alias,plc_datatype,comment,group\n")
        handle.write("MAIN.bPumpRun,pump_run,BOOL,Pump running,MAIN\n")
        handle.write("MAIN.rTankLevel,tank_level,REAL,Tank level,MAIN\n")
        handle.flush()
        handle.close()
        self.addCleanup(lambda: Path(handle.name).unlink(missing_ok=True))
        return handle.name

    def test_connect_dry_run(self):
        catalog = self._write_catalog_csv()
        ok = self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
            "dry_run": True,
            "symbol_catalog_path": catalog,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(len(self.connector._catalog), 2)

    def test_connect_live_can_manage_routes(self):
        ok = self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
            "local_ams_net_id": "1.2.3.4.1.1",
            "set_local_ams_net_id": True,
            "ensure_local_route": True,
            "ensure_remote_route": True,
            "route_username": "Administrator",
            "route_password": "secret",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertIn(("set_local_address", "1.2.3.4.1.1"), self.fake_pyads.calls)
        self.assertIn(("add_route", "5.34.23.1.1.1", "192.168.1.50"), self.fake_pyads.calls)
        remote_calls = [call for call in self.fake_pyads.calls if call[0] == "add_route_to_plc"]
        self.assertEqual(len(remote_calls), 1)

    def test_test_payload_is_valid(self):
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
        }))
        payload = self.connector.test()
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["device_name"], "TwinCAT Runtime")
        self.assertEqual(payload["data"]["metadata"]["session"]["transport"], "ads")

    def test_read_by_symbol_uses_catalog_alias_and_returns_value(self):
        catalog = self._write_catalog_csv()
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
            "symbol_catalog_path": catalog,
        }))
        payload = self.connector.read({"symbol": "pump_run"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["symbol"], "MAIN.bPumpRun")
        self.assertTrue(payload["data"]["records"][0]["value"])
        self.assertEqual(payload["data"]["metadata"]["addressing"]["symbols"][0]["requested_symbol"], "pump_run")

    def test_read_partial_when_one_symbol_fails(self):
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
        }))
        payload = self.connector.read({"symbols": ["MAIN.bPumpRun", "MAIN.Bad"]})
        validate_payload(payload)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_raw_read_requires_known_datatype(self):
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
        }))
        payload = self.connector.read({
            "operation": "raw",
            "raw_items": [{"index_group": 16448, "index_offset": 0, "plc_datatype": "INT"}],
        })
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 7)

    def test_discover_returns_symbols_preview(self):
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
            "discover_query": "MAIN.",
        }))
        items = self.connector.discover()
        symbol_items = [item for item in items if item.get("type") == "symbols"]
        self.assertTrue(symbol_items)
        self.assertEqual(symbol_items[0]["count"], 2)

    def test_profiles_json_string(self):
        self.assertTrue(self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
            "dry_run": True,
            "profiles": json.dumps({"main": {"symbols": ["MAIN.bPumpRun"], "domain": "production"}}),
        }))
        payload = self.connector.read({"profile": "main", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")

    def test_connect_rejects_missing_remote_route_credentials(self):
        ok = self.connector.connect({
            "host": "192.168.1.50",
            "ams_net_id": "5.34.23.1.1.1",
            "ensure_remote_route": True,
            "local_ams_net_id": "1.2.3.4.1.1",
        })
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()


class TestBeckhoffAdsDomainValidation(unittest.TestCase):
    def test_invalid_domain_is_rejected(self):
        connector = BeckhoffAdsConnector()
        connector.pyads_module = FakePyads()
        self.assertTrue(connector.connect({"host": "192.168.1.50", "ams_net_id": "5.34.23.1.1.1", "dry_run": True}))
        payload = connector.read({"symbol": "MAIN.bPumpRun", "domain": "invalid"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

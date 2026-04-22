import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.ethernet_ip.connector import EtherNetIPConnector
from core.schema import validate_payload


class FakeTag:
    def __init__(self, tag, value=None, type="DINT", error=None):
        self.tag = tag
        self.value = value
        self.type = type
        self.error = error


class FakeLogixDriver:
    def __init__(self, path, *, init_tags=True, init_program_tags=True, tag_namespace_filter=""):
        self.path = path
        self.init_tags = init_tags
        self.init_program_tags = init_program_tags
        self.tag_namespace_filter = tag_namespace_filter
        self.socket_timeout = None
        self.timeout = None
        self.open_results = [True]
        self.read_results = []
        self.closed = False
        self.read_calls = []
        self.info = {
            "vendor": "Rockwell Automation/Allen-Bradley",
            "product_type": "Programmable Logic Controller",
            "device_type": "1756-L83E/B",
            "serial": "ABC123",
            "name": "PLCA",
            "keyswitch": "REMOTE RUN",
            "revision": "28.13",
        }
        self.tags = {
            "TagA": {"data_type_name": "DINT", "tag_type": "atomic", "dimensions": [], "external_access": "Read/Write"},
            "TagB": {"data_type_name": "BOOL", "tag_type": "atomic", "dimensions": [], "external_access": "Read Only"},
        }

    def open(self):
        result = self.open_results.pop(0) if self.open_results else True
        if isinstance(result, Exception):
            raise result
        return result

    def read(self, *tags):
        self.read_calls.append(tags)
        if not self.read_results:
            raise AssertionError("No fake read result queued")
        result = self.read_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def close(self):
        self.closed = True


class FakeDriverFactory:
    def __init__(self, drivers):
        self.drivers = list(drivers)

    def __call__(self, path, **kwargs):
        if not self.drivers:
            raise AssertionError("No fake drivers left")
        driver = self.drivers.pop(0)
        driver.path = path
        driver.init_tags = kwargs.get("init_tags", True)
        driver.init_program_tags = kwargs.get("init_program_tags", True)
        driver.tag_namespace_filter = kwargs.get("tag_namespace_filter", "")
        return driver


class TestEtherNetIPConnector(unittest.TestCase):
    def setUp(self):
        self.c = EtherNetIPConnector()
        self.assertTrue(self.c.connect({"host": "127.0.0.1", "dry_run": True}))

    def test_connect_dry_run(self):
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.connection_path, "127.0.0.1")
        self.assertEqual(self.c._preflight_summary["mode"], "dry_run")
        self.assertTrue(self.c._preflight_summary["executed"])

    def test_connect_accepts_path_without_host(self):
        c = EtherNetIPConnector()
        self.assertTrue(c.connect({"path": "10.20.30.40/1", "dry_run": True}))
        self.assertEqual(c.connection_path, "10.20.30.40/1")
        self.assertEqual(c._last_source["host"], "10.20.30.40")

    def test_connect_validates_ranges(self):
        c = EtherNetIPConnector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "port": 70000}))
        self.assertFalse(c.connected)
        self.assertEqual(c._last_connect_error["code"], "config_error")

    def test_validate_config_parses_boolean_strings(self):
        c = EtherNetIPConnector()
        config = c._validate_config({
            "host": "127.0.0.1",
            "dry_run": "false",
            "init_tags": "true",
            "init_program_tags": "0",
        })
        self.assertFalse(config["dry_run"])
        self.assertTrue(config["init_tags"])
        self.assertFalse(config["init_program_tags"])

    def test_read_dry_run_single_tag(self):
        payload = self.c.read({"dry_run": True, "tag": "Program:MainProgram.Counter", "domain": "production"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["records"][0]["tag"], "Program:MainProgram.Counter")
        self.assertEqual(payload["data"]["records"][0]["quality"], "simulated")
        self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")
        self.assertIn("preflight_summary", payload["data"]["metadata"])
        validate_payload(payload)

    def test_read_dry_run_deduplicates_tags(self):
        payload = self.c.read({"dry_run": True, "tags": ["TagA", "TagA", "TagB"]})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["tag_count"], 2)
        self.assertEqual([record["tag"] for record in payload["data"]["records"]], ["TagA", "TagB"])

    def test_read_dry_run_enforces_max_read_tags(self):
        payload = self.c.read({"dry_run": True, "tags": [f"Tag{i}" for i in range(33)]})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_partial_when_some_tags_fail(self):
        self.c.connected = True
        self.c.client = FakeLogixDriver("127.0.0.1")
        self.c._last_config = {"host": "127.0.0.1", "max_read_tags": 32}
        self.c._config = dict(self.c._last_config)
        self.c._preflight_summary = self.c._build_preflight_summary(mode="live")
        self.c.client.read_results = [[FakeTag("GoodTag", 7), FakeTag("BadTag", None, error="tag does not exist")]]

        payload = self.c.read({"tags": ["GoodTag", "BadTag"]})

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read_error")
        self.assertEqual(payload["data"]["records"][0]["value"], 7)
        self.assertFalse(payload["data"]["records"][1]["ok"])
        self.assertEqual(payload["data"]["records"][1]["quality"], "bad")
        self.assertIn("stack_risk", payload["data"]["metadata"])
        self.assertIn("library_alternatives", payload["data"]["metadata"])
        self.assertIn("maturity", payload["data"]["metadata"])
        self.assertIn("preflight_summary", payload["data"]["metadata"])
        self.assertTrue(payload["data"]["metadata"]["maturity"]["structural_risk_open"])
        validate_payload(payload)

    def test_read_all_tag_not_found_errors_are_classified_and_return_records_in_details(self):
        self.c.connected = True
        self.c.client = FakeLogixDriver("127.0.0.1")
        self.c._last_config = {"host": "127.0.0.1", "max_read_tags": 32}
        self.c._config = dict(self.c._last_config)
        self.c.client.read_results = [[FakeTag("BadTag", None, error="tag does not exist")]]

        payload = self.c.read({"tag": "BadTag"})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "tag_not_found")
        self.assertEqual(payload["error"]["details"]["records"][0]["tag"], "BadTag")

    def test_read_reconnects_once_after_socket_failure(self):
        first = FakeLogixDriver("10.0.0.5/1")
        second = FakeLogixDriver("10.0.0.5/1")
        first.read_results = [
            ConnectionResetError("socket reset by peer"),
            ConnectionResetError("socket reset by peer"),
            ConnectionResetError("socket reset by peer"),
            ConnectionResetError("socket reset by peer"),
        ]
        second.read_results = [FakeTag("TagA", 77)]
        factory = FakeDriverFactory([first, second])
        fake_module = types.SimpleNamespace(__version__="1.2.14", LogixDriver=factory)

        c = EtherNetIPConnector()
        with patch.dict(sys.modules, {"pycomm3": fake_module}):
            self.assertTrue(c.connect({"host": "10.0.0.5", "slot": 1}))
            payload = c.read({"tag": "TagA"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertTrue(first.closed)
        self.assertIs(c.client, second)

    def test_connect_live_uses_pycomm3_driver(self):
        driver = FakeLogixDriver("unused")
        fake_module = types.SimpleNamespace(__version__="1.2.14", LogixDriver=FakeDriverFactory([driver]))

        with patch.dict(sys.modules, {"pycomm3": fake_module}):
            c = EtherNetIPConnector()
            ok = c.connect({
                "host": "10.0.0.5",
                "slot": 2,
                "timeout_seconds": 12,
                "init_tags": False,
                "init_program_tags": False,
                "tag_namespace_filter": "Program:Main",
            })

        self.assertTrue(ok)
        self.assertTrue(c.connected)
        self.assertEqual(c.connection_path, "10.0.0.5/2")
        self.assertEqual(driver.path, "10.0.0.5/2")
        self.assertEqual(driver.socket_timeout, 12)
        self.assertFalse(driver.init_tags)
        self.assertFalse(driver.init_program_tags)
        self.assertEqual(driver.tag_namespace_filter, "Program:Main")
        self.assertEqual(c._preflight_summary["mode"], "live")
        self.assertEqual(c._preflight_summary["tag_count"], 2)

    def test_test_reports_runtime_warning_in_dry_run(self):
        payload = self.c.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["mode"], "dry_run")
        self.assertIn("runtime_warning", payload["data"]["metadata"])
        self.assertIn("maturity", payload["data"]["metadata"])
        self.assertIn("preflight_summary", payload["data"]["metadata"])
        self.assertFalse(payload["data"]["metadata"]["maturity"]["ready_for_lab_claim"])
        validate_payload(payload)

    def test_test_returns_last_connect_error(self):
        c = EtherNetIPConnector()
        self.assertFalse(c.connect({"host": "127.0.0.1", "port": 70000}))
        payload = c.test()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")
        self.assertIn("preflight_summary", payload["error"]["details"])

    def test_connect_reports_missing_pycomm3_dependency(self):
        c = EtherNetIPConnector()
        with patch("connectors.ot.ethernet_ip.connector.importlib.import_module", side_effect=ImportError()):
            self.assertFalse(c.connect({"host": "10.0.0.5"}))
        self.assertEqual(c._last_connect_error["code"], "dependency_missing")

    def test_discover_without_connection_exposes_stack_caveats(self):
        items = self.c.discover()
        item_types = [item["type"] for item in items]
        self.assertIn("preflight", item_types)
        self.assertIn("stack_risk", item_types)
        self.assertIn("alternatives", item_types)
        self.assertIn("maturity", item_types)
        self.assertIn("query_support", item_types)
        self.assertIn("hint", item_types)
        self.assertIn("limitation", item_types)

    def test_discover_with_connection_returns_controller_and_tags(self):
        self.c.connected = True
        self.c.connection_path = "10.0.0.5/1"
        self.c.client = FakeLogixDriver("10.0.0.5/1")
        self.c._last_source = {"host": "10.0.0.5", "type": "plc", "vendor": "rockwell"}
        self.c._config = {"host": "10.0.0.5", "slot": 1, "max_read_tags": 32}
        self.c._preflight_summary = self.c._build_preflight_summary(mode="live")

        items = self.c.discover()

        self.assertEqual(items[0]["type"], "preflight")
        self.assertEqual(items[1]["type"], "stack_risk")
        self.assertEqual(items[2]["type"], "alternatives")
        self.assertEqual(items[3]["type"], "maturity")
        self.assertEqual(items[4]["type"], "query_support")
        self.assertEqual(items[5]["type"], "warning")
        controller = next(item for item in items if item["type"] == "controller")
        self.assertEqual(controller["path"], "10.0.0.5/1")
        self.assertEqual(controller["discover_scope"], "cached_uploaded_tag_catalog")
        self.assertTrue(any(item["type"] == "tag" for item in items))


if __name__ == "__main__":
    unittest.main()

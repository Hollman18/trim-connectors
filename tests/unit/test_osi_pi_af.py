import unittest
from unittest.mock import patch

from connectors.scada.osi_pi_af.connector import OsiPiAfConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://pi.local/piwebapi/test", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text if text else ("" if json_data is None else __import__("json").dumps(json_data))
        self.headers = headers or {"Content-Type": "application/json"}
        self.url = url
        self.reason = reason

    @property
    def text(self):
        return self._text

    def json(self):
        if self._json_data is None:
            raise ValueError("no json")
        return self._json_data


class FakeSession:
    def __init__(self, responses=None):
        self.headers = {}
        self.verify = True
        self.auth = None
        self.responses = list(responses or [])
        self.calls = []
        self.closed = False

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        if not self.responses:
            raise AssertionError("unexpected request")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestOsiPiAfConnector(unittest.TestCase):
    def setUp(self):
        self.connector = OsiPiAfConnector()

    def test_connect_accepts_af_aliases_and_sets_af_scope(self):
        ok = self.connector.connect({
            "asset_framework_base_url": "https://pi.local",
            "asset_server": "AFSRV01",
            "database": "PlantDB",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.config["base_url"], "https://pi.local")
        self.assertEqual(self.connector.config["af_server"], "AFSRV01")
        self.assertEqual(self.connector.config["af_database"], "PlantDB")
        self.assertEqual(self.connector._last_source["product"], "pi_asset_framework")

    def test_read_rejects_point_path_by_default(self):
        self.assertTrue(self.connector.connect({"host": "pi.local", "dry_run": True}))
        payload = self.connector.read({"operation": "current", "paths": ["\\\\PISRV01\\sinusoid"]})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_current_af_attribute_path_uses_attribute_resolution(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"WebId": "A0TEST", "Name": "Speed", "Path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"}, url="https://pi.local/piwebapi/attributes"),
            FakeResponse(status_code=200, json_data={
                "WebId": "A0TEST",
                "Name": "Speed",
                "Path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed",
                "Value": {"Timestamp": "2026-04-20T00:00:00Z", "Value": 88.2, "Good": True}
            }, url="https://pi.local/piwebapi/streams/A0TEST/value"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"af_base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "paths": ["\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"]})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["web_id"], "A0TEST")
        self.assertEqual(payload["data"]["records"][0]["value"], 88.2)
        validate_payload(payload)

    def test_test_enriches_payload_with_af_checks(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"ProductVersion": "2023", "Status": "Healthy"}, url="https://pi.local/piwebapi/system"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "PISRV01"}]}, url="https://pi.local/piwebapi/dataservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "AFSRV01"}]}, url="https://pi.local/piwebapi/assetservers"),
            FakeResponse(status_code=200, json_data={"WebId": "AF1", "Name": "AFSRV01", "Path": "\\\\AFSRV01"}, url="https://pi.local/piwebapi/assetservers"),
            FakeResponse(status_code=200, json_data={"WebId": "DB1", "Name": "PlantDB", "Path": "\\\\AFSRV01\\PlantDB"}, url="https://pi.local/piwebapi/assetdatabases"),
            FakeResponse(status_code=200, json_data={"WebId": "EL1", "Name": "Pump 01", "Path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01"}, url="https://pi.local/piwebapi/elements"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({
                "base_url": "https://pi.local",
                "af_server": "AFSRV01",
                "af_database": "PlantDB",
                "default_element_path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01",
                "dry_run": True,
            }))
            self.connector.config["dry_run"] = False
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertIn("af_checks", payload["data"]["metadata"])
        self.assertEqual(payload["data"]["metadata"]["af_checks"]["af_database"]["name"], "PlantDB")
        validate_payload(payload)

    def test_discover_returns_af_databases_elements_and_attributes(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "PISRV01", "WebId": "DS1"}]}, url="https://pi.local/piwebapi/dataservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "AFSRV01", "WebId": "AF1"}]}, url="https://pi.local/piwebapi/assetservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "Pump 01|Speed", "WebId": "A1"}]}, url="https://pi.local/piwebapi/search/query"),
            FakeResponse(status_code=200, json_data={"WebId": "AF1", "Name": "AFSRV01", "Path": "\\\\AFSRV01"}, url="https://pi.local/piwebapi/assetservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"WebId": "DB1", "Name": "PlantDB", "Path": "\\\\AFSRV01\\PlantDB"}]}, url="https://pi.local/piwebapi/assetservers/AF1/assetdatabases"),
            FakeResponse(status_code=200, json_data={"WebId": "DB1", "Name": "PlantDB", "Path": "\\\\AFSRV01\\PlantDB"}, url="https://pi.local/piwebapi/assetdatabases"),
            FakeResponse(status_code=200, json_data={"Items": [{"WebId": "EL1", "Name": "Pump 01", "Path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01"}]}, url="https://pi.local/piwebapi/assetdatabases/DB1/elements"),
            FakeResponse(status_code=200, json_data={"WebId": "EL1", "Name": "Pump 01", "Path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01"}, url="https://pi.local/piwebapi/elements"),
            FakeResponse(status_code=200, json_data={"Items": [{"WebId": "AT1", "Name": "Speed", "Path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"}]}, url="https://pi.local/piwebapi/elements/EL1/attributes"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({
                "base_url": "https://pi.local",
                "af_server": "AFSRV01",
                "af_database": "PlantDB",
                "discover_element_path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01",
                "discover_query": "Pump",
                "dry_run": True,
            }))
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        item_types = {item.get("type") for item in items}
        self.assertIn("asset_databases", item_types)
        self.assertIn("elements", item_types)
        self.assertIn("attributes", item_types)
        self.assertIn("af_scope", item_types)

    def test_test_dry_run_includes_af_scope_config(self):
        self.assertTrue(self.connector.connect({
            "base_url": "https://pi.local",
            "af_server": "AFSRV01",
            "af_database": "PlantDB",
            "default_element_path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01",
            "dry_run": True,
        }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["scope"]["integration"], "pi_web_api_af")
        self.assertEqual(payload["data"]["metadata"]["af_scope_config"]["af_database"], "PlantDB")
        validate_payload(payload)


if __name__ == "__main__":
    unittest.main()

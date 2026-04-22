import json
import unittest
from unittest.mock import Mock, patch

from connectors.mes.mes_critical_manufacturing.connector import MesCriticalManufacturingConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://mes.example.com/datamanager/odata/CDM", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text if text else ("" if json_data is None else json.dumps(json_data))
        self.content = content if content is not None else self._text.encode("utf-8")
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


class TestMesCriticalManufacturingConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MesCriticalManufacturingConnector()

    def test_connect_pat_uses_basic_authorization_header(self):
        ok = self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "pat",
            "pat_token": "pat-abc",
            "default_root": "CDM",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["auth"]["mode"], "pat")
        self.assertTrue(self.connector.client["session"].headers["Authorization"].startswith("Basic "))

    @patch("connectors.mes.mes_critical_manufacturing.connector.requests.post")
    def test_connect_client_credentials_fetches_token(self, mock_post: Mock):
        mock_post.return_value = FakeResponse(json_data={"access_token": "oauth-token", "token_type": "Bearer"})
        ok = self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "client_credentials",
            "tenant_name": "cmf",
            "client_id": "MES",
            "client_secret": "super-secret",
            "scope": "MES",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["auth"]["mode"], "client_credentials")
        self.assertEqual(self.connector.client["session"].headers["Authorization"], "Bearer oauth-token")

    def test_read_dry_run_sanitizes_authorization_header(self):
        self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "bearer",
            "access_token": "super-secret",
            "default_root": "CDM",
            "preflight_on_connect": False,
        })
        payload = self.connector.read({
            "operation": "dataset",
            "dataset": "MaterialMovement",
            "select": "Material_Name,Step_Name",
            "limit": 10,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"].get("Authorization"), "***")
        self.assertIn("%24top=10", request["url"])

    def test_read_dataset_pagination_via_odata_nextlink(self):
        self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "default_root": "CDM",
            "max_pages": 3,
            "preflight_on_connect": False,
        })
        responses = [
            FakeResponse(
                json_data={
                    "@odata.context": "$metadata#MaterialMovement",
                    "value": [{"Material_Name": "Cookie01"}],
                    "@odata.nextLink": "https://mes.example.com/datamanager/odata/CDM/MaterialMovement?$top=1&$skip=1",
                },
                url="https://mes.example.com/datamanager/odata/CDM/MaterialMovement?$top=1&$skip=0",
            ),
            FakeResponse(
                json_data={
                    "@odata.context": "$metadata#MaterialMovement",
                    "value": [{"Material_Name": "Cookie02"}],
                },
                url="https://mes.example.com/datamanager/odata/CDM/MaterialMovement?$top=1&$skip=1",
            ),
        ]
        calls = []

        def fake_request(method, url, headers=None, data=None, json=None, timeout=None):
            calls.append({"method": method, "url": url, "headers": headers, "data": data, "json": json, "timeout": timeout})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({
            "operation": "dataset",
            "dataset": "MaterialMovement",
            "limit": 1,
            "max_pages": 2,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(calls[0]["method"], "GET")

    def test_test_uses_service_document(self):
        self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "default_root": "CDM",
            "preflight_on_connect": False,
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"value": [{"name": "MaterialMovement"}, {"name": "ResourceLayout"}]})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["service_count_preview"], 2)

    def test_discover_returns_service_document_and_metadata_preview(self):
        self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "discover_roots": ["CDM"],
            "preflight_on_connect": False,
        })
        responses = [
            FakeResponse(json_data={"value": [{"name": "MaterialMovement"}, {"name": "ResourceLayout"}]}, url="https://mes.example.com/datamanager/odata/CDM"),
            FakeResponse(text='<?xml version="1.0"?><EntityContainer><EntitySet Name="MaterialMovement" /><EntitySet Name="ResourceLayout" /></EntityContainer>', headers={"Content-Type": "application/xml"}, url="https://mes.example.com/datamanager/odata/CDM/$metadata"),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "capabilities")
        self.assertEqual(items[1]["type"], "configuration")
        self.assertEqual(items[2]["type"], "service_document")
        self.assertEqual(items[2]["service_count_preview"], 2)
        self.assertEqual(items[3]["type"], "metadata")
        self.assertIn("MaterialMovement", items[3]["entities_preview"])

    def test_read_maps_429_to_rate_limit(self):
        self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "preflight_on_connect": False,
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Content-Type": "application/json", "Retry-After": "7"}, reason="Too Many Requests")
        payload = self.connector.read({"operation": "dataset", "dataset": "MaterialMovement"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")

    def test_discover_keeps_partial_results_when_one_root_fails(self):
        self.connector.connect({
            "base_url": "https://mes.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "discover_roots": ["CDM", "ODS"],
            "preflight_on_connect": False,
        })
        responses = [
            FakeResponse(json_data={"value": [{"name": "MaterialMovement"}]}, url="https://mes.example.com/datamanager/odata/CDM"),
            FakeResponse(text='<?xml version="1.0"?><EntityContainer><EntitySet Name="MaterialMovement" /></EntityContainer>', headers={"Content-Type": "application/xml"}, url="https://mes.example.com/datamanager/odata/CDM/$metadata"),
            FakeResponse(status_code=404, json_data={"error": "missing"}, url="https://mes.example.com/datamanager/odata/ODS", reason="Not Found"),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertIn("service_document", [item["type"] for item in items])
        error_items = [item for item in items if item["type"] == "root_error"]
        self.assertEqual(len(error_items), 1)
        self.assertEqual(error_items[0]["root"], "ODS")


if __name__ == "__main__":
    unittest.main()

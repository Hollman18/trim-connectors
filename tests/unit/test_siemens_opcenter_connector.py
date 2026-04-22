import json
import unittest

from connectors.mes.siemens_opcenter.connector import SiemensOpcenterConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://opcenter.example.com/api/odata/Execution", reason="OK"):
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


class TestSiemensOpcenterConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SiemensOpcenterConnector()

    def test_connect_bearer_auth(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "odata_base_path": "/api/odata",
            "service_root": "Execution",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.auth_mode, "bearer")
        self.assertEqual(self.connector.client["session"].headers["Authorization"], "Bearer token-abc")

    def test_connect_session_cookie_auth(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "session",
            "session_cookie_name": "JSESSIONID",
            "session_id": "session-123",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].cookies.get("JSESSIONID"), "session-123")

    def test_read_dry_run_redacts_headers(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "api_key_header",
            "api_key": "super-secret",
            "api_key_header": "X-API-Key",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        payload = self.connector.read({
            "operation": "entity_set",
            "root": "Execution",
            "entity_set": "Orders",
            "limit": 10,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"]["X-API-Key"], "***")
        self.assertIn("%24top=10", request["url"])

    def test_read_entity_set_paginates_via_nextlink(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "service_root": "Execution",
            "max_pages": 3,
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(
                json_data={
                    "value": [{"Id": "ORD-1"}],
                    "@odata.nextLink": "https://opcenter.example.com/api/odata/Execution/Orders?$top=1&$skip=1",
                },
                url="https://opcenter.example.com/api/odata/Execution/Orders?$top=1&$skip=0",
            ),
            FakeResponse(
                json_data={
                    "value": [{"Id": "ORD-2"}],
                },
                url="https://opcenter.example.com/api/odata/Execution/Orders?$top=1&$skip=1",
            ),
        ]
        calls = []

        def fake_request(method, url, headers=None, data=None, json=None, timeout=None):
            calls.append({"method": method, "url": url, "headers": headers, "data": data, "json": json, "timeout": timeout})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({
            "operation": "entity_set",
            "entity_set": "Orders",
            "limit": 1,
            "max_pages": 2,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(calls[0]["method"], "GET")

    def test_test_uses_service_document(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "service_root": "Execution",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"value": [{"name": "Orders"}, {"name": "Materials"}]})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["service_count_preview"], 2)

    def test_discover_returns_capabilities_service_document_and_metadata(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "discover_roots": ["Execution"],
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(json_data={"value": [{"name": "Orders"}, {"name": "Materials"}]}),
            FakeResponse(text='<?xml version="1.0"?><EntityContainer><EntitySet Name="Orders" /><EntitySet Name="Materials" /></EntityContainer>', headers={"Content-Type": "application/xml"}, url="https://opcenter.example.com/api/odata/Execution/$metadata"),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "capabilities")
        self.assertEqual(items[1]["type"], "configuration")
        self.assertEqual(items[2]["type"], "service_document")
        self.assertEqual(items[3]["type"], "metadata")
        self.assertIn("Orders", items[3]["entities_preview"])

    def test_read_maps_429_to_rate_limit(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "bearer",
            "access_token": "token-abc",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Content-Type": "application/json", "Retry-After": "5"}, reason="Too Many Requests")
        payload = self.connector.read({"operation": "entity_set", "entity_set": "Orders"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "5")

    def test_request_mode_supports_generic_endpoint(self):
        ok = self.connector.connect({
            "base_url": "https://opcenter.example.com",
            "auth_mode": "none",
            "preflight_on_connect": False,
        })
        self.assertTrue(ok)
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"value": [{"pong": True}]}, url="https://opcenter.example.com/api/custom/ping")
        payload = self.connector.read({
            "operation": "request",
            "path": "/api/custom/ping",
            "response_mode": "json",
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["pong"], True)

    def test_connect_preflight_hits_service_document(self):
        calls = []

        def fake_request(_session, method, url, headers=None, data=None, json=None, timeout=None):
            calls.append({"method": method, "url": url, "timeout": timeout})
            return FakeResponse(json_data={"value": [{"name": "Orders"}]}, url=url)

        with unittest.mock.patch("connectors.mes.siemens_opcenter.connector.requests.Session.request", new=fake_request):
            ok = self.connector.connect({
                "base_url": "https://opcenter.example.com",
                "auth_mode": "none",
                "service_root": "Execution",
                "preflight_on_connect": True,
                "connect_timeout_seconds": 7,
            })
        self.assertTrue(ok)
        self.assertEqual(calls[0]["method"], "GET")
        self.assertIn("/api/odata/Execution", calls[0]["url"])
        self.assertEqual(calls[0]["timeout"], 7.0)


if __name__ == "__main__":
    unittest.main()

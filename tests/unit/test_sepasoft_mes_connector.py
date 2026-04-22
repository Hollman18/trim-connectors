import json
import unittest

from connectors.mes.sepasoft_mes.connector import SepasoftMesConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://gateway.example.com/system/webdev/trim_api/api/v1/mes/read", reason="OK"):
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


class TestSepasoftMesConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SepasoftMesConnector()

    def test_connect_webdev_basic_auth(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "integration_mode": "webdev",
            "auth_mode": "basic",
            "username": "demo",
            "password": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.auth_mode, "basic")
        self.assertEqual(self.connector.client["read_url"], "https://gateway.example.com:8043/system/webdev/trim_api/api/v1/mes/read")

    def test_connect_session_cookie_auth(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "session",
            "session_cookie_name": "JSESSIONID",
            "session_id": "session-123",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].cookies.get("JSESSIONID"), "session-123")

    def test_read_dry_run_redacts_api_key(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "api_key_header",
            "api_key_header": "X-API-Key",
            "api_key": "super-secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        payload = self.connector.read({
            "operation": "resource",
            "resource": "production_runs",
            "line": "L1",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"]["X-API-Key"], "***")
        self.assertEqual(request["json"]["resource"], "production_runs")

    def test_read_resource_paginates_via_next_link(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(
                json_data={
                    "records": [{"id": "RUN-1"}],
                    "next": "https://gateway.example.com/system/webdev/trim_api/api/v1/mes/read?page=2",
                },
                url="https://gateway.example.com/system/webdev/trim_api/api/v1/mes/read?page=1",
            ),
            FakeResponse(
                json_data={"records": [{"id": "RUN-2"}]},
                url="https://gateway.example.com/system/webdev/trim_api/api/v1/mes/read?page=2",
            ),
        ]
        calls = []

        def fake_request(method, url, headers=None, data=None, json=None, timeout=None):
            calls.append({"method": method, "url": url, "headers": headers, "data": data, "json": json, "timeout": timeout})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        self.connector.connected = True
        payload = self.connector.read({
            "operation": "resource",
            "resource": "production_runs",
            "limit": 1,
            "max_pages": 2,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(calls[0]["method"], "POST")

    def test_test_hits_gateway_and_healthcheck(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
            "healthcheck_path": "/health",
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(status_code=200, text="OK", headers={"Content-Type": "text/plain"}, url="https://gateway.example.com:8043/StatusPing"),
            FakeResponse(json_data={"status": "ok", "module": "sepasoft"}, url="https://gateway.example.com:8043/system/webdev/trim_api/api/v1/health"),
        ]
        self.connector.config["dry_run"] = False
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        record = payload["data"]["records"][0]
        self.assertEqual(record["gateway_status_code"], 200)
        self.assertEqual(record["healthcheck_sample"]["status"], "ok")

    def test_discover_reads_capabilities_and_discover_endpoints(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(json_data={"records": [{"resource": "production_runs"}, {"resource": "equipment"}]}, url=self.connector.client["capabilities_url"]),
            FakeResponse(json_data={"records": [{"name": "Line 1"}, {"name": "Line 2"}]}, url=self.connector.client["discover_url"]),
        ]
        self.connector.config["dry_run"] = False
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "capabilities")
        endpoint_types = [item["type"] for item in items]
        self.assertIn("capabilities_endpoint", endpoint_types)
        self.assertIn("discover_endpoint", endpoint_types)

    def test_read_maps_429_to_rate_limit(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.connector.connected = True
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Content-Type": "application/json", "Retry-After": "7"}, reason="Too Many Requests")
        payload = self.connector.read({"operation": "resource", "resource": "production_runs"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")

    def test_profile_merging_applies_defaults(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
            "profiles": {
                "active_runs": {
                    "operation": "resource",
                    "resource": "production_runs",
                    "filters": {"status": "ACTIVE"},
                    "limit": 5,
                }
            },
        })
        self.assertTrue(ok)
        payload = self.connector.read({
            "profile": "active_runs",
            "line": "L2",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["json"]["resource"], "production_runs")
        self.assertEqual(request["json"]["filters"]["status"], "ACTIVE")
        self.assertEqual(request["json"]["line"], "L2")

    def test_read_metadata_includes_resource_traceability(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.connector.connected = True
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"records": [{"id": "RUN-1"}]}, url=self.connector.client["read_url"])
        payload = self.connector.read({"operation": "resource", "resource": "production_runs", "limit": 1})
        self.assertEqual(payload["status"], "ok")
        metadata = payload["data"]["metadata"]
        self.assertEqual(metadata["operation"], "resource")
        self.assertEqual(metadata["resource"], "production_runs")
        self.assertEqual(metadata["resource_path"], self.connector.client["read_url"])

    def test_discover_keeps_endpoint_errors_as_partial_results(self):
        ok = self.connector.connect({
            "base_url": "https://gateway.example.com:8043",
            "project": "trim_api",
            "auth_mode": "none",
            "dry_run": True,
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(status_code=404, json_data={"error": "missing"}, url=self.connector.client["capabilities_url"], reason="Not Found"),
            FakeResponse(json_data={"records": [{"name": "Line 1"}]}, url=self.connector.client["discover_url"]),
        ]
        self.connector.config["dry_run"] = False
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        endpoint_errors = [item for item in items if item["type"] == "endpoint_error"]
        self.assertEqual(len(endpoint_errors), 1)
        self.assertEqual(endpoint_errors[0]["phase"], "capabilities")
        self.assertIn("discover_endpoint", [item["type"] for item in items])


if __name__ == "__main__":
    unittest.main()

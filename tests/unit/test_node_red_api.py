import json
import unittest
from unittest.mock import patch

from connectors.scada.node_red_api.connector import NodeRedApiConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="http://node-red.local:1880/test", reason="OK"):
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


class FakeSession:
    def __init__(self, responses=None, post_responses=None):
        self.headers = {}
        self.verify = True
        self.auth = None
        self.responses = list(responses or [])
        self.post_responses = list(post_responses or [])
        self.calls = []
        self.post_calls = []
        self.closed = False

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        if not self.responses:
            raise AssertionError(f"unexpected request {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def post(self, url, **kwargs):
        self.post_calls.append({"url": url, "kwargs": kwargs})
        if not self.post_responses:
            raise AssertionError(f"unexpected post {url}")
        response = self.post_responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestNodeRedApiConnector(unittest.TestCase):
    def setUp(self):
        self.connector = NodeRedApiConnector()

    def test_connect_dry_run_builds_admin_urls(self):
        ok = self.connector.connect({
            "base_url": "http://node-red.local:1880",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["settings_url"], "http://node-red.local:1880/settings")
        self.assertEqual(self.connector.client["flows_url"], "http://node-red.local:1880/flows")
        self.assertEqual(self.connector.client["nodes_url"], "http://node-red.local:1880/nodes")

    def test_connect_with_credentials_exchanges_token_and_preflights(self):
        fake_session = FakeSession(
            responses=[
                FakeResponse(status_code=200, json_data={"type": "credentials"}, url="http://node-red.local:1880/auth/login"),
                FakeResponse(status_code=200, json_data={"version": "3.1.0", "httpNodeRoot": "/"}, url="http://node-red.local:1880/settings"),
            ],
            post_responses=[
                FakeResponse(status_code=200, json_data={"access_token": "abc123", "token_type": "Bearer"}, url="http://node-red.local:1880/auth/token"),
            ],
        )
        with patch("connectors.scada.node_red_api.connector.requests.Session", return_value=fake_session):
            ok = self.connector.connect({
                "base_url": "http://node-red.local:1880",
                "auth_mode": "credentials",
                "username": "admin",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertEqual(fake_session.headers["Authorization"], "Bearer abc123")
        self.assertEqual(fake_session.post_calls[0]["kwargs"]["data"]["client_id"], "node-red-admin")
        self.assertEqual(fake_session.post_calls[0]["kwargs"]["data"]["grant_type"], "password")

    def test_connect_with_bearer_sets_authorization_header(self):
        ok = self.connector.connect({
            "base_url": "http://node-red.local:1880",
            "auth_mode": "bearer",
            "access_token": "token-123",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].headers["Authorization"], "Bearer token-123")

    def test_connect_rejects_invalid_api_version(self):
        ok = self.connector.connect({
            "base_url": "http://node-red.local:1880",
            "api_version": "v3",
            "dry_run": True,
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_test_dry_run_returns_configured(self):
        self.connector.connect({
            "base_url": "http://node-red.local:1880",
            "dry_run": True,
        })
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_flows_returns_v2_flows_and_rev_metadata(self):
        fake_session = FakeSession(responses=[
            FakeResponse(
                status_code=200,
                json_data={
                    "rev": "abc-123",
                    "flows": [
                        {"id": "tab-1", "type": "tab", "label": "Main"},
                        {"id": "inject-1", "type": "inject", "z": "tab-1", "name": "Tick"},
                    ],
                },
                url="http://node-red.local:1880/flows",
            )
        ])
        with patch("connectors.scada.node_red_api.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "http://node-red.local:1880",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "flows"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["rev"], "abc-123")
        self.assertEqual(payload["data"]["metadata"]["api_version"], "v2")
        self.assertEqual(payload["data"]["records"][0]["name"], "Main")
        self.assertEqual(payload["data"]["records"][0]["flow_kind"], "tab")
        self.assertEqual(payload["data"]["records"][1]["name"], "Tick")
        self.assertEqual(payload["data"]["records"][1]["tab_id"], "tab-1")
        validate_payload(payload)

    def test_read_flow_requires_flow_id(self):
        self.connector.connect({"base_url": "http://node-red.local:1880", "dry_run": True})
        payload = self.connector.read({"operation": "flow"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_sanitizes_authorization_header(self):
        self.connector.connect({
            "base_url": "http://node-red.local:1880",
            "auth_mode": "bearer",
            "access_token": "top-secret",
            "dry_run": True,
        })
        payload = self.connector.read({"operation": "settings", "dry_run": True})
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"]["Authorization"], "***")
        self.assertEqual(request["url"], "http://node-red.local:1880/settings")

    def test_read_maps_auth_error(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=401, text="unauthorized", headers={"Content-Type": "text/plain"}, url="http://node-red.local:1880/settings", reason="Unauthorized")
        ])
        with patch("connectors.scada.node_red_api.connector.requests.Session", return_value=fake_session):
            self.connector.connect({"base_url": "http://node-red.local:1880", "dry_run": True})
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "settings"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_discover_returns_runtime_summary(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"type": "credentials"}, url="http://node-red.local:1880/auth/login"),
            FakeResponse(status_code=200, json_data={"version": "3.1.0", "httpNodeRoot": "/api", "user": {"username": "admin", "permissions": "*"}}, url="http://node-red.local:1880/settings"),
            FakeResponse(status_code=200, json_data=[
                {"id": "node-red/function", "name": "function", "types": ["function"], "enabled": True, "module": "node-red", "version": "3.1.0"}
            ], url="http://node-red.local:1880/nodes"),
            FakeResponse(status_code=200, json_data={"rev": "abc-123", "flows": [{"id": "tab-1", "type": "tab", "label": "Main"}]}, url="http://node-red.local:1880/flows"),
        ])
        with patch("connectors.scada.node_red_api.connector.requests.Session", return_value=fake_session):
            self.connector.connect({"base_url": "http://node-red.local:1880", "dry_run": True})
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        settings_items = [item for item in items if item.get("type") == "settings"]
        flows_items = [item for item in items if item.get("type") == "flows"]
        self.assertTrue(settings_items)
        self.assertEqual(settings_items[0]["version"], "3.1.0")
        self.assertEqual(settings_items[0]["runtime_summary"]["user"]["username"], "admin")
        self.assertTrue(flows_items)
        self.assertEqual(flows_items[0]["rev"], "abc-123")
        self.assertEqual(flows_items[0]["tab_count"], 1)

    def test_request_operation_builds_admin_relative_path(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"id": "node-red/function", "name": "function"}, url="http://node-red.local:1880/nodes/node-red/function")
        ])
        with patch("connectors.scada.node_red_api.connector.requests.Session", return_value=fake_session):
            self.connector.connect({"base_url": "http://node-red.local:1880", "dry_run": True})
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "request", "method": "GET", "path": "/nodes/node-red/function"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(fake_session.calls[0]["url"], "http://node-red.local:1880/nodes/node-red/function")
        self.assertEqual(payload["data"]["records"][0]["module_id"], "node-red/function")
        self.assertEqual(payload["data"]["records"][0]["module"], "node-red")


if __name__ == "__main__":
    unittest.main()


    def test_test_live_reports_preflight_summary(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"type": "credentials"}, url="http://node-red.local:1880/auth/login"),
            FakeResponse(status_code=200, json_data={"version": "3.1.0", "httpNodeRoot": "/", "user": {"username": "admin"}}, url="http://node-red.local:1880/settings"),
        ])
        with patch("connectors.scada.node_red_api.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "http://node-red.local:1880",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["api_version"], "v2")
        self.assertTrue(payload["data"]["metadata"]["preflight_summary"]["settings_user_present"])
        validate_payload(payload)

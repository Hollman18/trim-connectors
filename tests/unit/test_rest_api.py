import base64
import json
import os
import unittest
from unittest.mock import Mock, patch

from connectors.integrations.rest_api.connector import RESTAPIConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://api.example.com/test", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text if text else (json.dumps(json_data) if json_data is not None else "")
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


class TestRESTAPIConnector(unittest.TestCase):
    def setUp(self):
        self.connector = RESTAPIConnector()

    def test_connect_dry_run_and_test_payload(self):
        ok = self.connector.connect({"base_url": "https://api.example.com", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")

    def test_connect_resolves_nested_env_and_string_bools(self):
        os.environ["REST_API_KEY"] = "secret-token"
        ok = self.connector.connect({
            "base_url": "https://api.example.com",
            "auth_mode": "apikey",
            "api_key": "env:REST_API_KEY",
            "verify_tls": "false",
            "headers": {"X-Env": "env:REST_API_KEY"},
            "default_params": {"tenant": "env:REST_API_KEY"},
        })
        self.assertTrue(ok)
        self.assertFalse(self.connector.client["verify_tls"])
        self.assertEqual(self.connector.client["session"].headers["X-Env"], "secret-token")
        self.assertEqual(self.connector.client["default_params"]["tenant"], "secret-token")
        self.assertEqual(self.connector.client["session"].headers["X-API-Key"], "secret-token")

    def test_connect_rejects_non_http_base_url(self):
        ok = self.connector.connect({"base_url": "ftp://example.com"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_does_not_fail_logging_case_insensitive_headers(self):
        ok = self.connector.connect({"base_url": "https://example.com"})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)

    def test_read_dry_run_includes_sanitized_request(self):
        self.connector.connect({
            "base_url": "https://api.example.com",
            "auth_mode": "bearer",
            "access_token": "super-secret",
        })
        payload = self.connector.read({"dry_run": True, "path": "/v1/assets", "method": "POST", "json": {"x": 1}})
        self.assertEqual(payload["status"], "ok")
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"]["Authorization"], "***")
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["url"], "https://api.example.com/v1/assets")

    def test_read_rejects_multiple_body_modes(self):
        self.connector.connect({"base_url": "https://api.example.com", "dry_run": True})
        payload = self.connector.read({"json": {"x": 1}, "form": {"y": 2}})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_request_uses_query_api_key_and_cursor_pagination(self):
        self.connector.connect({
            "base_url": "https://api.example.com",
            "auth_mode": "apikey",
            "api_key": "secret",
            "api_key_location": "query",
            "pagination": {"strategy": "cursor", "cursor_path": "meta.next_cursor", "cursor_param": "cursor", "max_pages": 5},
        })
        responses = [
            FakeResponse(json_data={"data": [{"id": 1}], "meta": {"next_cursor": "abc"}}),
            FakeResponse(json_data={"data": [{"id": 2}], "meta": {"next_cursor": None}}),
        ]
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append({"method": method, "url": url, "kwargs": kwargs})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({"path": "/v1/assets", "record_path": "data"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(calls[0]["kwargs"]["params"]["api_key"], "secret")
        self.assertEqual(calls[1]["kwargs"]["params"]["cursor"], "abc")

    def test_read_follows_next_url_strategy(self):
        self.connector.connect({"base_url": "https://api.example.com", "pagination": {"strategy": "next_url", "next_url_path": "links.next", "max_pages": 3}})
        responses = [
            FakeResponse(json_data={"items": [{"id": 1}], "links": {"next": "/v1/assets?page=2"}}),
            FakeResponse(json_data={"items": [{"id": 2}], "links": {"next": None}}, url="https://api.example.com/v1/assets?page=2"),
        ]
        urls = []

        def fake_request(method, url, **kwargs):
            urls.append(url)
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({"path": "/v1/assets"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(urls, ["https://api.example.com/v1/assets", "https://api.example.com/v1/assets?page=2"])

    def test_read_text_and_binary_responses(self):
        self.connector.connect({"base_url": "https://api.example.com"})

        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(
            headers={"Content-Type": "text/plain"},
            text="hello world",
            content=b"hello world",
        )
        text_payload = self.connector.read({"path": "/health", "response_mode": "text"})
        self.assertEqual(text_payload["status"], "ok")
        self.assertEqual(text_payload["data"]["records"][0]["type"], "text")

        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(
            headers={"Content-Type": "application/pdf"},
            text="",
            content=b"\x01\x02\x03",
        )
        binary_payload = self.connector.read({"path": "/report.pdf", "response_mode": "binary", "binary_encoding": "hex"})
        self.assertEqual(binary_payload["status"], "ok")
        self.assertEqual(binary_payload["data"]["records"][0]["content"], "010203")

    def test_http_errors_are_mapped(self):
        self.connector.connect({"base_url": "https://api.example.com"})

        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=401, text="unauthorized", reason="Unauthorized")
        auth_payload = self.connector.read({"path": "/secure"})
        self.assertEqual(auth_payload["status"], "error")
        self.assertEqual(auth_payload["error"]["code"], "auth_error")

        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=429, text="slow down", headers={"Content-Type": "text/plain", "Retry-After": "7"}, reason="Too Many Requests")
        rate_payload = self.connector.read({"path": "/limited"})
        self.assertEqual(rate_payload["error"]["code"], "rate_limit")
        self.assertEqual(rate_payload["error"]["details"]["retry_after"], "7")

        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=422, json_data={"error": "bad payload"}, reason="Unprocessable Entity")
        client_payload = self.connector.read({"path": "/validate"})
        self.assertEqual(client_payload["error"]["code"], "permanent_connection_error")

    @patch("connectors.integrations.rest_api.connector.requests.post")
    def test_oauth2_client_credentials_supports_basic_auth_and_json_body(self, mock_post: Mock):
        mock_post.return_value = FakeResponse(json_data={"access_token": "oauth-token"})
        ok = self.connector.connect({
            "base_url": "https://api.example.com",
            "auth_mode": "oauth2_client_credentials",
            "token_url": "https://auth.example.com/oauth/token",
            "client_id": "client-id",
            "client_secret": "client-secret",
            "token_use_basic_auth": True,
            "send_client_credentials_in_body": False,
            "token_body_format": "json",
            "scope": "assets:read",
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].headers["Authorization"], "Bearer oauth-token")
        kwargs = mock_post.call_args.kwargs
        self.assertIn("Authorization", kwargs["headers"])
        self.assertEqual(kwargs["json"], {"grant_type": "client_credentials", "scope": "assets:read"})

    def test_read_profile_merges_defaults_and_query_overrides(self):
        ok = self.connector.connect({
            "base_url": "https://api.example.com",
            "profiles": {
                "assets": {
                    "path": "/v1/assets",
                    "method": "GET",
                    "params": {"limit": 50, "site": "A"},
                    "headers": {"X-Profile": "assets"},
                    "pagination": {"strategy": "page", "page_param": "page", "max_pages": 2},
                    "record_path": "data.items",
                }
            },
        })
        self.assertTrue(ok)
        calls = []
        responses = [
            FakeResponse(json_data={"data": {"items": [{"id": 1}, {"id": 2}]}, "count": 2}),
            FakeResponse(json_data={"data": {"items": [{"id": 3}]}, "count": 1, "next": None}),
        ]

        def fake_request(method, url, **kwargs):
            calls.append({"method": method, "url": url, "kwargs": kwargs})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({"profile": "assets", "params": {"site": "B"}})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "assets")
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual(calls[0]["url"], "https://api.example.com/v1/assets")
        self.assertEqual(calls[0]["kwargs"]["params"]["limit"], 50)
        self.assertEqual(calls[0]["kwargs"]["params"]["site"], "B")
        self.assertEqual(calls[0]["kwargs"]["headers"]["X-Profile"], "assets")
        self.assertEqual(calls[1]["kwargs"]["params"]["page"], 2)
        self.assertEqual(payload["data"]["metadata"]["request_url"], "https://api.example.com/v1/assets?limit=50&site=B")
        self.assertEqual(payload["data"]["metadata"]["record_count"], 3)
        self.assertEqual(payload["data"]["metadata"]["count"], 1)
        self.assertEqual(payload["data"]["metadata"]["visited_urls"], [
            "https://api.example.com/test",
            "https://api.example.com/test",
        ])

    def test_read_unknown_profile_returns_config_error(self):
        self.connector.connect({"base_url": "https://api.example.com", "profiles": {"known": {"path": "/v1/known"}}})
        payload = self.connector.read({"profile": "missing"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_discover_lists_profiles_without_live_docs_call(self):
        self.connector.connect({"base_url": "https://api.example.com", "profiles": {"assets": {"path": "/v1/assets"}}})
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[0]["available_profiles"], ["assets"])

    def test_discover_summarizes_openapi_document(self):
        self.connector.connect({"base_url": "https://api.example.com", "openapi_path": "/openapi.json"})
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={
            "openapi": "3.0.3",
            "info": {"title": "Example API", "version": "2026.04"},
            "paths": {
                "/v1/assets": {"get": {"operationId": "listAssets"}, "post": {"operationId": "createAsset"}},
                "/v1/assets/{id}": {"get": {"operationId": "getAsset"}},
            },
            "components": {"securitySchemes": {"ApiKeyAuth": {"type": "apiKey"}}},
        })
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "openapi")
        self.assertEqual(items[0]["title"], "Example API")
        self.assertEqual(items[0]["endpoint_count"], 2)
        self.assertEqual(items[0]["auth_schemes"], ["ApiKeyAuth"])
        self.assertEqual(items[0]["endpoints_preview"][0]["methods"], ["GET", "POST"])

    def test_extract_path_supports_bracket_notation(self):
        payload = {"data": {"items": [{"id": 1}, {"id": 2}]}}
        self.assertEqual(self.connector._extract_path(payload, "data.items[1].id"), 2)


if __name__ == "__main__":
    unittest.main()

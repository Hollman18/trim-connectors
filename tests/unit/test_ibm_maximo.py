import os
import unittest
from unittest.mock import patch

from connectors.cmms.ibm_maximo.connector import IbmMaximoConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://maximo.example.com/maximo/oslc/os/mxapiasset", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text if text else ("" if json_data is None else __import__("json").dumps(json_data))
        self.content = content if content is not None else self.text.encode("utf-8")
        self.headers = headers or {"Content-Type": "application/json"}
        self.url = url
        self.reason = reason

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

    def request(self, method, url, params=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "timeout": timeout, "headers": dict(self.headers), "auth": self.auth})
        if not self.responses:
            raise AssertionError(f"unexpected request {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestIbmMaximoConnector(unittest.TestCase):
    def setUp(self):
        self.connector = IbmMaximoConnector()

    def test_connect_dry_run_maxauth(self):
        ok = self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
            "default_object_structure": "mxapiasset",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["api_family"], "oslc")
        self.assertIn("maxauth", {k.lower() for k in self.connector.client["session"].headers.keys()})

    def test_connect_resolves_nested_env_values(self):
        os.environ["MAXIMO_TOKEN"] = "env-token"
        ok = self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "bearer",
            "access_token": "env:MAXIMO_TOKEN",
            "headers": {"X-Test": "env:MAXIMO_TOKEN"},
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].headers["Authorization"], "Bearer env-token")
        self.assertEqual(self.connector.client["session"].headers["X-Test"], "env-token")

    def test_read_dry_run_object_structure(self):
        self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
            "default_object_structure": "mxapiasset",
            "dry_run": True,
        })
        payload = self.connector.read({
            "mode": "object_structure",
            "object_structure": "mxapiasset",
            "select": "assetnum,description,status",
            "where": "status=\"OPERATING\"",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["domain"], "maintenance")
        self.assertEqual(payload["data"]["records"][0]["assetnum"], "ASSET-100")
        self.assertEqual(payload["data"]["metadata"]["record_count"], 1)
        self.assertIn("oslc.select=assetnum%2Cdescription%2Cstatus", payload["data"]["metadata"]["request"]["url"])

    @patch("connectors.cmms.ibm_maximo.connector.requests.Session")
    def test_read_object_structure_paginates_with_next_page(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={
                "member": [{"assetnum": "A1"}],
                "responseInfo": {"nextPage": {"href": "https://maximo.example.com/maximo/oslc/os/mxapiasset?pageno=2"}},
            }, url="https://maximo.example.com/maximo/oslc/os/mxapiasset?oslc.pageSize=1"),
            FakeResponse(json_data={
                "member": [{"assetnum": "A2"}],
                "responseInfo": {},
            }, url="https://maximo.example.com/maximo/oslc/os/mxapiasset?pageno=2"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
        }))

        payload = self.connector.read({
            "mode": "object_structure",
            "object_structure": "mxapiasset",
            "page_size": 1,
            "max_pages": 5,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(fake_session.calls[1]["url"], "https://maximo.example.com/maximo/oslc/os/mxapiasset?pageno=2")

    @patch("connectors.cmms.ibm_maximo.connector.requests.Session")
    def test_test_uses_configured_test_path(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(
                json_data={"member": []},
                url="https://maximo.example.com/maximo/oslc/os/mxapiasset?lean=1",
                headers={"Content-Type": "application/json", "x-request-id": "req-123"},
            )
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "bearer",
            "access_token": "secret-token",
            "test_path": "/maximo/oslc/os/mxapiasset?lean=1",
        }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["domain"], "maintenance")
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")
        self.assertEqual(payload["data"]["metadata"]["trace"]["x-request-id"], "req-123")
        self.assertEqual(fake_session.calls[0]["url"], "https://maximo.example.com/maximo/oslc/os/mxapiasset?lean=1")

    @patch("connectors.cmms.ibm_maximo.connector.requests.Session")
    def test_discover_reads_discovery_paths_and_object_structures(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(
                json_data={"member": [{"href": "/maximo/oslc/os/mxapiasset"}]},
                url="https://maximo.example.com/maximo/oslc/os",
                headers={"Content-Type": "application/json", "x-request-id": "disc-1"},
            ),
            FakeResponse(json_data={"member": [{"assetnum": "A1", "description": "Pump"}]}, url="https://maximo.example.com/maximo/oslc/os/mxapiasset?lean=1&oslc.pageSize=1"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
            "discovery_paths": ["/maximo/oslc/os"],
            "discover_object_structures": ["mxapiasset"],
        }))
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "capabilities")
        self.assertEqual(items[1]["type"], "discovery_path")
        self.assertEqual(items[1]["trace"]["x-request-id"], "disc-1")
        self.assertEqual(items[2]["type"], "object_structure_sample")
        self.assertEqual(items[2]["object_structure"], "mxapiasset")
        self.assertEqual(items[2]["entity_hint"], "asset")

    @patch("connectors.cmms.ibm_maximo.connector.requests.Session")
    def test_read_maps_429_to_rate_limit(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(
                status_code=429,
                json_data={"error": "Too many requests"},
                headers={"Content-Type": "application/json", "Retry-After": "7"},
                reason="Too Many Requests",
            )
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
        }))
        payload = self.connector.read({"mode": "path", "path": "/maximo/oslc/os"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")

    @patch("connectors.cmms.ibm_maximo.connector.requests.Session")
    def test_connect_preflight_populates_test_and_discover_metadata(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(
                json_data={"member": []},
                url="https://maximo.example.com/maximo/oslc/os/mxapiasset?lean=1",
                headers={"Content-Type": "application/json", "x-request-id": "pref-1"},
            ),
            FakeResponse(json_data={"member": []}, url="https://maximo.example.com/maximo/oslc/os/mxapiasset?lean=1"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
            "connect_preflight": True,
            "test_path": "/maximo/oslc/os/mxapiasset?lean=1",
        }))
        test_payload = self.connector.test()
        self.assertEqual(test_payload["status"], "ok")
        self.assertEqual(test_payload["data"]["metadata"]["preflight"]["trace"]["x-request-id"], "pref-1")
        discover_items = self.connector.discover()
        self.assertEqual(discover_items[0]["type"], "capabilities")

    def test_unknown_profile_returns_config_error(self):
        self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
            "dry_run": True,
            "profiles": {"assets": {"object_structure": "mxapiasset"}},
        })
        payload = self.connector.read({"profile": "missing", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    @patch("connectors.cmms.ibm_maximo.connector.requests.Session")
    def test_path_read_stays_raw_and_exposes_trace_metadata(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(
                json_data={"member": [{"href": "/maximo/oslc/os/custom"}]},
                url="https://maximo.example.com/custom/path?foo=1",
                headers={"Content-Type": "application/json", "x-correlation-id": "corr-77"},
            )
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "base_url": "https://maximo.example.com",
            "auth_mode": "maxauth",
            "username": "mxuser",
            "password": "mxpass",
        }))
        payload = self.connector.read({"mode": "path", "path": "/custom/path", "params": {"foo": 1}})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["domain"], "raw")
        self.assertEqual(payload["data"]["metadata"]["trace"]["x-correlation-id"], "corr-77")
        self.assertEqual(payload["data"]["metadata"]["record_count"], 1)


if __name__ == "__main__":
    unittest.main()

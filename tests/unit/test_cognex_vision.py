import unittest
from unittest.mock import patch

from connectors.iot.cognex_vision.connector import CognexVisionConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://cognex.local/test", reason="OK"):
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
            raise AssertionError(f"unexpected request {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestCognexVisionConnector(unittest.TestCase):
    def setUp(self):
        self.connector = CognexVisionConnector()

    def test_connect_dry_run_builds_base_urls_and_api_key(self):
        ok = self.connector.connect({
            "host": "cognex.local",
            "use_tls": True,
            "device_family": "in_sight",
            "auth_mode": "api_key",
            "api_key": "secret-key",
            "api_key_header": "X-API-Key",
            "health_path": "/status",
            "results_path": "/results/latest",
            "jobs_path": "/jobs",
            "discover_paths": ["/info", "/recipes"],
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["base_url"], "https://cognex.local:443")
        self.assertEqual(self.connector.client["session"].headers["X-API-Key"], "secret-key")
        self.assertEqual(self.connector.client["results_url"], "https://cognex.local:443/results/latest")
        self.assertEqual(len(self.connector.client["discover_urls"]), 2)

    def test_connect_live_basic_auth_preflight(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"status": "ok"}, url="https://cognex.local/")
        ])
        with patch("connectors.iot.cognex_vision.connector.requests.Session", return_value=fake_session):
            ok = self.connector.connect({
                "base_url": "https://cognex.local",
                "device_family": "dataman",
                "auth_mode": "basic",
                "username": "operator",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertEqual(fake_session.auth, ("operator", "secret"))
        self.assertEqual(fake_session.calls[0]["url"], "https://cognex.local/")

    def test_connect_rejects_missing_token_for_bearer(self):
        ok = self.connector.connect({
            "base_url": "https://cognex.local",
            "auth_mode": "bearer",
            "dry_run": True,
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_test_dry_run_returns_configured_payload(self):
        self.connector.connect({
            "base_url": "https://cognex.local",
            "device_family": "in_sight",
            "dry_run": True,
        })
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_result_json_normalizes_records(self):
        fake_session = FakeSession(responses=[
            FakeResponse(
                status_code=200,
                json_data={
                    "results": [
                        {"id": "r1", "decode": "ABC123", "score": 99.1, "timestamp": "2026-04-20T04:00:00Z"}
                    ],
                    "job": "Main",
                },
                url="https://cognex.local/api/results/latest",
            )
        ])
        with patch("connectors.iot.cognex_vision.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://cognex.local",
                "results_path": "/api/results/latest",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "result"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], "ABC123")
        self.assertEqual(payload["data"]["metadata"]["job"], "Main")
        validate_payload(payload)

    def test_read_status_xml_normalizes_payload(self):
        fake_session = FakeSession(responses=[
            FakeResponse(
                status_code=200,
                text="<status><state>Online</state><health>Good</health></status>",
                headers={"Content-Type": "application/xml"},
                url="https://cognex.local/status",
            )
        ])
        with patch("connectors.iot.cognex_vision.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://cognex.local",
                "health_path": "/status",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "status"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["status"], "Good")
        validate_payload(payload)

    def test_read_request_dry_run_sanitizes_headers(self):
        self.connector.connect({
            "base_url": "https://cognex.local",
            "dry_run": True,
        })
        payload = self.connector.read({
            "operation": "request",
            "path": "/api/v1/results",
            "headers": {"Authorization": "Bearer secret"},
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["request"]["headers"]["Authorization"], "***")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["operation"], "request")
        self.assertEqual(payload["data"]["metadata"]["preflight_summary"]["status"], "not_run")
        validate_payload(payload)

    def test_read_request_blocks_absolute_urls_by_default(self):
        self.connector.connect({
            "base_url": "https://cognex.local",
            "dry_run": True,
        })
        payload = self.connector.read({
            "operation": "request",
            "path": "https://other-host.local/api/results",
        })
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_maps_auth_error(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=401, text="unauthorized", headers={"Content-Type": "text/plain"}, url="https://cognex.local/status", reason="Unauthorized")
        ])
        with patch("connectors.iot.cognex_vision.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://cognex.local",
                "health_path": "/status",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "status"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_discover_returns_live_previews(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"state": "Online", "health": "Good"}, url="https://cognex.local/status"),
            FakeResponse(status_code=200, json_data={"jobs": [{"name": "Main"}, {"name": "Fallback"}]}, url="https://cognex.local/jobs"),
            FakeResponse(status_code=200, json_data={"results": [{"decode": "ABC123"}]}, url="https://cognex.local/results"),
            FakeResponse(status_code=200, json_data={"version": "1.2.3", "family": "In-Sight"}, url="https://cognex.local/info"),
        ])
        with patch("connectors.iot.cognex_vision.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://cognex.local",
                "health_path": "/status",
                "jobs_path": "/jobs",
                "results_path": "/results",
                "discover_paths": ["/info"],
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        kinds = [item.get("type") for item in items]
        self.assertIn("status", kinds)
        self.assertIn("jobs", kinds)
        self.assertIn("results", kinds)
        self.assertIn("endpoint", kinds)

    def test_profiles_are_applied(self):
        self.connector.connect({
            "base_url": "https://cognex.local",
            "results_path": "/results",
            "dry_run": True,
            "profiles": {
                "latest_quality": {
                    "operation": "result",
                    "domain": "quality"
                }
            },
        })
        payload = self.connector.read({"profile": "latest_quality", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "quality")


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch

from connectors.scada.ignition.connector import IgnitionConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://ignition.local/test", reason="OK"):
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


class TestIgnitionConnector(unittest.TestCase):
    def setUp(self):
        self.connector = IgnitionConnector()

    def test_connect_dry_run_builds_default_webdev_urls(self):
        ok = self.connector.connect({
            "base_url": "https://ignition.local:8043",
            "project": "trim_api",
            "dry_run": True,
            "auth_mode": "basic",
            "username": "demo",
            "password": "secret",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["gateway_health_url"], "https://ignition.local:8043/StatusPing")
        self.assertEqual(self.connector.client["read_url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/read")
        self.assertEqual(self.connector.client["browse_url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/browse")
        self.assertEqual(self.connector.client["history_url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/history")

    def test_connect_live_runs_statusping_preflight(self):
        fake_session = FakeSession(responses=[FakeResponse(status_code=200, json_data={"status": "OK"}, url="https://ignition.local:8043/StatusPing")])
        with patch("connectors.scada.ignition.connector.requests.Session", return_value=fake_session):
            ok = self.connector.connect({
                "base_url": "https://ignition.local:8043",
                "project": "trim_api",
                "auth_mode": "basic",
                "username": "demo",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertEqual(fake_session.auth, ("demo", "secret"))
        self.assertEqual(fake_session.calls[0]["url"] if isinstance(fake_session.calls[0], dict) else fake_session.calls[0]["url"], "https://ignition.local:8043/StatusPing")

    def test_connect_rejects_webdev_without_project(self):
        ok = self.connector.connect({
            "base_url": "https://ignition.local:8043",
            "integration_mode": "webdev",
            "dry_run": True,
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_test_dry_run_returns_configured(self):
        self.connector.connect({
            "base_url": "https://ignition.local:8043",
            "project": "trim_api",
            "dry_run": True,
        })
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_current_dry_run_returns_preview(self):
        self.connector.connect({
            "base_url": "https://ignition.local:8043",
            "project": "trim_api",
            "dry_run": True,
        })
        payload = self.connector.read({
            "operation": "current",
            "paths": ["[default]Plant/Line1/Speed"],
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["request"]["url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/read")
        validate_payload(payload)

    def test_read_current_normalizes_results(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "results": [
                    {"fullPath": "[default]Plant/Line1/Speed", "value": 123.4, "quality": "Good", "timestamp": "2026-04-19T22:00:00Z"}
                ],
                "provider": "default",
            }, url="https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/read")
        ])
        with patch("connectors.scada.ignition.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://ignition.local:8043",
                "project": "trim_api",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({
                "operation": "current",
                "paths": ["[default]Plant/Line1/Speed"],
            })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["path"], "[default]Plant/Line1/Speed")
        self.assertEqual(payload["data"]["records"][0]["display_path"], "[default]Plant/Line1/Speed")
        self.assertEqual(payload["data"]["records"][0]["name"], "Speed")
        self.assertEqual(payload["data"]["records"][0]["value"], 123.4)
        self.assertEqual(payload["data"]["metadata"]["provider"], "default")
        self.assertEqual(payload["data"]["metadata"]["requested_path_count"], 1)
        validate_payload(payload)

    def test_read_history_uses_history_endpoint(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "rows": [
                    {"t_stamp": "2026-04-19T00:00:00Z", "value": 10.0},
                    {"t_stamp": "2026-04-19T00:01:00Z", "value": 11.0},
                ]
            }, url="https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/history")
        ])
        with patch("connectors.scada.ignition.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://ignition.local:8043",
                "project": "trim_api",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({
                "operation": "history",
                "paths": ["[default]Plant/Line1/Speed"],
                "start_date": "2026-04-19T00:00:00Z",
                "end_date": "2026-04-19T01:00:00Z",
            })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["timestamp"], "2026-04-19T00:00:00Z")
        self.assertEqual(payload["data"]["records"][0]["path"], "[default]Plant/Line1/Speed")
        self.assertEqual(fake_session.calls[0]["url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/history")
        validate_payload(payload)

    def test_read_maps_auth_error(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=401, text="unauthorized", headers={"Content-Type": "text/plain"}, reason="Unauthorized")
        ])
        with patch("connectors.scada.ignition.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://ignition.local:8043",
                "project": "trim_api",
                "dry_run": True,
            })
            self.connector.config["dry_run"] = False
            payload = self.connector.read({
                "operation": "current",
                "paths": ["[default]Plant/Line1/Speed"],
            })
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_discover_returns_browse_preview(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "results": [
                    {"fullPath": "[default]Folder/Tag_A", "name": "Tag_A", "tagType": "AtomicTag", "hasChildren": False},
                    {"fullPath": "[default]Folder/SubFolder", "name": "SubFolder", "tagType": "Folder", "hasChildren": True},
                ]
            }, url="https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/browse")
        ])
        with patch("connectors.scada.ignition.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://ignition.local:8043",
                "project": "trim_api",
                "dry_run": True,
                "discover_root_path": "[default]",
            })
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        browse_items = [item for item in items if item.get("type") == "browse"]
        self.assertTrue(browse_items)
        self.assertEqual(browse_items[0]["root_path"], "[default]")
        self.assertEqual(browse_items[0]["nodes"][0]["path"], "[default]Folder/Tag_A")


if __name__ == "__main__":
    unittest.main()


    def test_test_live_reports_configured_endpoints(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"status": "OK"}, url="https://ignition.local:8043/StatusPing"),
            FakeResponse(status_code=200, json_data={"alive": True}, url="https://ignition.local:8043/system/webdev/trim_api/api/v1/health"),
        ])
        with patch("connectors.scada.ignition.connector.requests.Session", return_value=fake_session):
            self.connector.connect({
                "base_url": "https://ignition.local:8043",
                "project": "trim_api",
                "preflight_on_connect": False,
            })
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertIn("configured_endpoints", record)
        self.assertEqual(record["configured_endpoints"]["read_url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/read")
        self.assertTrue(payload["data"]["metadata"]["preflight_summary"]["healthcheck_configured"])
        validate_payload(payload)

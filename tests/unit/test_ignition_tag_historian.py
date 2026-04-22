import unittest
from unittest.mock import patch

from connectors.scada.ignition_tag_historian.connector import IgnitionTagHistorianConnector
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


class TestIgnitionTagHistorianConnector(unittest.TestCase):
    def setUp(self):
        self.connector = IgnitionTagHistorianConnector()

    def test_connector_id_matches_manifest_name(self):
        self.assertEqual(self.connector.connector_id, "ignition_tag_historian")

    def test_connect_dry_run_builds_default_webdev_urls(self):
        ok = self.connector.connect({
            "base_url": "https://ignition.local:8043",
            "project": "trim_api",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["history_url"], "https://ignition.local:8043/system/webdev/trim_api/api/v1/tags/history")

    def test_read_history_normalizes_dataset_columns_rows(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "columns": ["t_stamp", "value", "quality"],
                "rows": [
                    ["2026-04-19T00:00:00Z", 10.0, "Good"],
                    ["2026-04-19T00:01:00Z", 11.0, "Good"],
                ],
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
                "range_hours": 1,
            })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["timestamp"], "2026-04-19T00:00:00Z")
        self.assertEqual(payload["data"]["records"][0]["value"], 10.0)
        validate_payload(payload)

    def test_discover_dry_run_includes_history_operation(self):
        self.connector.connect({
            "base_url": "https://ignition.local:8043",
            "project": "trim_api",
            "dry_run": True,
        })
        items = self.connector.discover()
        dry_run = [item for item in items if item.get("type") == "dry_run"]
        self.assertTrue(dry_run)
        self.assertIn("history", dry_run[0]["available_operations"])
        self.assertEqual(dry_run[0]["source"]["product"], "ignition_tag_historian")
        notes = [item for item in items if item.get("type") == "notes" and item.get("integration") == "ignition_tag_historian_webdev"]
        self.assertTrue(notes)

    def test_read_history_sets_historian_metadata_and_source(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "rows": [{"t_stamp": "2026-04-19T00:00:00Z", "value": 10.0}]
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
                "range_hours": 1,
            })
        self.assertEqual(payload["source"]["product"], "ignition_tag_historian")
        self.assertTrue(payload["data"]["metadata"]["historian_mode"])
        self.assertIn("/tags/history", payload["data"]["metadata"]["history_endpoint"])
        validate_payload(payload)


if __name__ == "__main__":
    unittest.main()

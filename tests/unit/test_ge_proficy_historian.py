import unittest
from unittest.mock import patch

from connectors.scada.ge_proficy_historian.connector import GeProficyHistorianConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://historian.local/historian-rest-api/v1/test", reason="OK"):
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


class TestGeProficyHistorianConnector(unittest.TestCase):
    def setUp(self):
        self.connector = GeProficyHistorianConnector()

    def test_connect_dry_run_builds_historian_urls(self):
        ok = self.connector.connect({
            "host": "historian.local",
            "use_tls": True,
            "auth_mode": "basic",
            "username": "demo",
            "password": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["health_url"], "https://historian.local:443/historian-rest-api/v1/info")
        self.assertEqual(self.connector.client["tags_url"], "https://historian.local:443/historian-rest-api/v1/tags")

    def test_connect_live_runs_health_preflight(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"status": "ok"}, url="https://historian.local/historian-rest-api/v1/info")
        ])
        with patch("connectors.scada.ge_proficy_historian.connector.requests.Session", return_value=fake_session):
            ok = self.connector.connect({
                "base_url": "https://historian.local",
                "auth_mode": "basic",
                "username": "demo",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertEqual(fake_session.auth, ("demo", "secret"))
        self.assertEqual(fake_session.calls[0]["url"], "https://historian.local/historian-rest-api/v1/info")

    def test_test_dry_run_returns_configured(self):
        self.assertTrue(self.connector.connect({"host": "historian.local", "dry_run": True}))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_current_dry_run_returns_preview(self):
        self.assertTrue(self.connector.connect({"host": "historian.local", "dry_run": True}))
        payload = self.connector.read({
            "operation": "current",
            "tags": ["Plant1.Line2.Tank101.Level"],
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertIn("/tags/Plant1.Line2.Tank101.Level/current", payload["data"]["metadata"]["request"]["url"])
        validate_payload(payload)

    def test_read_current_normalizes_value_payload(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "TagName": "Plant1.Line2.Tank101.Level",
                "Value": {"Timestamp": "2026-04-20T00:00:00Z", "Value": 55.2, "Good": True},
                "Units": "%"
            }, url="https://historian.local/historian-rest-api/v1/tags/Plant1.Line2.Tank101.Level/current"),
        ])
        with patch("connectors.scada.ge_proficy_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://historian.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "tag": "Plant1.Line2.Tank101.Level"})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["tag_name"], "Plant1.Line2.Tank101.Level")
        self.assertEqual(record["value"], 55.2)
        self.assertEqual(record["quality"], "good")
        self.assertEqual(record["units"], "%")
        self.assertEqual(payload["data"]["metadata"]["resolved_tags"], ["Plant1.Line2.Tank101.Level"])
        validate_payload(payload)

    def test_read_history_flattens_items(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "TagName": "Utilities.Boiler01.SteamFlow",
                "Items": [
                    {"Timestamp": "2026-04-20T00:00:00Z", "Value": 10.0, "Good": True},
                    {"Timestamp": "2026-04-20T00:01:00Z", "Value": 10.5, "Good": True},
                ]
            }, url="https://historian.local/historian-rest-api/v1/tags/Utilities.Boiler01.SteamFlow/history"),
        ])
        with patch("connectors.scada.ge_proficy_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://historian.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "history", "tag": "Utilities.Boiler01.SteamFlow", "range_hours": 1})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["records"][0]["timestamp"], "2026-04-20T00:00:00Z")
        validate_payload(payload)

    def test_read_maps_auth_error(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=401, text="unauthorized", headers={"Content-Type": "text/plain"}, reason="Unauthorized")
        ])
        with patch("connectors.scada.ge_proficy_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://historian.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "tag": "Plant1.Line2.Tank101.Level"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_read_returns_partial_when_some_tags_fail(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "TagName": "good.tag",
                "Value": {"Timestamp": "2026-04-20T00:00:00Z", "Value": 1.0, "Good": True}
            }),
            FakeResponse(status_code=404, text="missing", headers={"Content-Type": "text/plain"}, reason="Not Found"),
        ])
        with patch("connectors.scada.ge_proficy_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://historian.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "tags": ["good.tag", "missing.tag"]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read")
        validate_payload(payload)

    def test_discover_returns_tags_preview(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"Items": [{"tagName": "TagA"}, {"tagName": "TagB"}]}, url="https://historian.local/historian-rest-api/v1/tags"),
        ])
        with patch("connectors.scada.ge_proficy_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://historian.local", "dry_run": True, "discover_query": "Tag"}))
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        tags_items = [item for item in items if item.get("type") == "tags"]
        self.assertTrue(tags_items)
        self.assertEqual(tags_items[0]["metadata"]["count"], 2)
        self.assertEqual(tags_items[0]["items"][0]["tag_name"], "TagA")


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch

from connectors.scada.canary_historian.connector import CanaryHistorianConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://canary.local:55236/api/v2/test", reason="OK"):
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


class TestCanaryHistorianConnector(unittest.TestCase):
    def setUp(self):
        self.connector = CanaryHistorianConnector()

    def test_connect_dry_run_builds_read_api_urls(self):
        ok = self.connector.connect({
            "host": "canary.local",
            "use_tls": True,
            "auth_mode": "api_token",
            "api_token": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["timezones_url"], "https://canary.local:55236/api/v2/getTimeZones")
        self.assertEqual(self.connector.client["tag_data_url"], "https://canary.local:55236/api/v2/getTagData2")

    def test_connect_username_password_fetches_user_token_and_preflight(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "userToken": "USER-1"}, url="https://canary.local:55236/api/v2/getUserToken"),
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "timeZones": ["UTC"]}, url="https://canary.local:55236/api/v2/getTimeZones"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            ok = self.connector.connect({
                "base_url": "https://canary.local:55236",
                "auth_mode": "username_password",
                "username": "DOMAIN\\demo",
                "password": "secret",
                "application": "trim-tests",
            })
        self.assertTrue(ok)
        self.assertEqual(self.connector.config["user_token"], "USER-1")
        self.assertEqual(fake_session.calls[0]["url"], "https://canary.local:55236/api/v2/getUserToken")
        self.assertEqual(fake_session.calls[1]["url"], "https://canary.local:55236/api/v2/getTimeZones")

    def test_test_dry_run_returns_configured(self):
        self.assertTrue(self.connector.connect({"host": "canary.local", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_current_dry_run_returns_preview(self):
        self.assertTrue(self.connector.connect({"host": "canary.local", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
        payload = self.connector.read({
            "operation": "current",
            "tags": ["{Diagnostics}.Sys.Memory Physical"],
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertIn("/api/v2/getTagData2", payload["data"]["metadata"]["request"]["url"])
        validate_payload(payload)

    def test_read_current_normalizes_canary_samples(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "statusCode": "Good",
                "errors": [],
                "data": {
                    "{Diagnostics}.Sys.Memory Physical": [
                        {"t": "2026-04-20T00:00:00Z", "v": 55.2, "q": 192}
                    ]
                }
            }, url="https://canary.local:55236/api/v2/getTagData2"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "tag": "{Diagnostics}.Sys.Memory Physical"})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["tag_name"], "{Diagnostics}.Sys.Memory Physical")
        self.assertEqual(record["value"], 55.2)
        self.assertEqual(record["quality"], "good")
        validate_payload(payload)

    def test_read_history_aggregate_flattens_payload(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "statusCode": "Good",
                "errors": [],
                "data": {
                    "TagA": [
                        {"t": "2026-04-20T00:00:00Z", "v": 10.0, "q": 192},
                        {"t": "2026-04-20T01:00:00Z", "v": 11.0, "q": 192}
                    ],
                    "TagB": [
                        {"t": "2026-04-20T00:00:00Z", "v": 20.0, "q": 64}
                    ]
                },
                "continuation": ["NEXT-A", "NEXT-B"]
            }, url="https://canary.local:55236/api/v2/getTagData2"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({
                "operation": "history",
                "tags": ["TagA", "TagB"],
                "start_time": "2026-04-20T00:00:00Z",
                "end_time": "2026-04-20T02:00:00Z",
                "aggregate_name": "TimeAverage2",
                "aggregate_interval": "1:00:00",
            })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual(payload["data"]["metadata"]["continuation"], ["NEXT-A", "NEXT-B"])
        self.assertEqual(payload["data"]["records"][2]["quality"], "uncertain")
        validate_payload(payload)

    def test_read_browse_assisted_without_explicit_tags(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "tags": ["TagA", "TagB"]}, url="https://canary.local:55236/api/v2/browseTags"),
            FakeResponse(status_code=200, json_data={
                "statusCode": "Good",
                "errors": [],
                "data": {
                    "TagA": [{"t": "2026-04-20T00:00:00Z", "v": 1.0, "q": 192}],
                    "TagB": [{"t": "2026-04-20T00:00:00Z", "v": 2.0, "q": 192}]
                }
            }, url="https://canary.local:55236/api/v2/getTagData2"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "path": "{Diagnostics}", "search": "Sys.Memory", "max_size": 10})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertTrue(payload["data"]["metadata"]["tag_resolution"]["browse_assisted"])
        self.assertEqual(payload["data"]["metadata"]["resolved_tags"], ["TagA", "TagB"])
        validate_payload(payload)

    def test_read_returns_partial_when_api_errors_and_data_coexist(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "statusCode": "Good",
                "errors": ["TagB not found"],
                "data": {
                    "TagA": [{"t": "2026-04-20T00:00:00Z", "v": 1.0, "q": 192}]
                }
            }, url="https://canary.local:55236/api/v2/getTagData2"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "tags": ["TagA", "TagB"]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read")
        validate_payload(payload)

    def test_read_maps_api_auth_error(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"statusCode": "Unauthorized", "errors": ["invalid token"]}, url="https://canary.local:55236/api/v2/getTagData2"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "tags": ["TagA"]})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_test_live_collects_counts(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "timeZones": ["UTC", "Eastern Standard Time"]}, url="https://canary.local:55236/api/v2/getTimeZones"),
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "views": {"Main": {"sequence": "1"}}}, url="https://canary.local:55236/api/v2/browseStatus"),
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "nodes": {"Diagnostics": {"fullPath": "{Diagnostics}", "hasNodes": True, "hasTags": True}}}, url="https://canary.local:55236/api/v2/browseNodes"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["timezones_count"], 2)
        self.assertEqual(payload["data"]["records"][0]["views_count"], 1)
        validate_payload(payload)

    def test_discover_returns_nodes_and_tags(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "views": {"Main": {"sequence": "1"}}}, url="https://canary.local:55236/api/v2/browseStatus"),
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "nodes": {"Diagnostics": {"fullPath": "{Diagnostics}", "hasNodes": True, "hasTags": True}}}, url="https://canary.local:55236/api/v2/browseNodes"),
            FakeResponse(status_code=200, json_data={"statusCode": "Good", "errors": [], "tags": ["TagA", "TagB"], "continuation": "NEXT"}, url="https://canary.local:55236/api/v2/browseTags"),
        ])
        with patch("connectors.scada.canary_historian.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://canary.local:55236", "auth_mode": "api_token", "api_token": "secret", "dry_run": True, "discover_query": "Tag"}))
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        nodes = [item for item in items if item.get("type") == "nodes"]
        tags = [item for item in items if item.get("type") == "tags"]
        self.assertTrue(nodes)
        self.assertTrue(tags)
        self.assertEqual(nodes[0]["metadata"]["count"], 1)
        self.assertEqual(tags[0]["metadata"]["continuation"], "NEXT")


if __name__ == "__main__":
    unittest.main()

import os
import unittest
from unittest.mock import patch

from connectors.cmms.servicenow.connector import ServiceNowConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://instance.service-now.com/api/now/table/incident", reason="OK"):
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


class TestServiceNowConnector(unittest.TestCase):
    def setUp(self):
        self.connector = ServiceNowConnector()

    def test_connect_dry_run_access_token(self):
        ok = self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["base_url"], "https://instance.service-now.com")
        self.assertEqual(self.connector.client["auth_mode"], "access_token")

    def test_connect_resolves_nested_env_values(self):
        os.environ["SN_TOKEN"] = "env-token"
        ok = self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "env:SN_TOKEN",
            "headers": {"X-Test": "env:SN_TOKEN"},
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].headers["X-Test"], "env-token")

    @patch("connectors.cmms.servicenow.connector.requests.post")
    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_connect_oauth_password_fetches_token(self, mock_session_cls, mock_post):
        fake_session = FakeSession()
        mock_session_cls.return_value = fake_session
        mock_post.return_value = FakeResponse(
            status_code=200,
            json_data={"access_token": "oauth-token", "token_type": "Bearer"},
            url="https://instance.service-now.com/oauth_token.do",
        )

        ok = self.connector.connect({
            "auth_mode": "oauth_password",
            "base_url": "https://instance.service-now.com",
            "client_id": "client-id",
            "client_secret": "client-secret",
            "username": "demo",
            "password": "pass123",
        })

        self.assertTrue(ok)
        self.assertEqual(fake_session.headers["Authorization"], "Bearer oauth-token")
        self.assertEqual(mock_post.call_args.kwargs["data"]["grant_type"], "password")

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_connect_basic_sets_requests_auth(self, mock_session_cls):
        fake_session = FakeSession()
        mock_session_cls.return_value = fake_session
        ok = self.connector.connect({
            "auth_mode": "basic",
            "base_url": "https://instance.service-now.com",
            "username": "demo",
            "password": "pass123",
        })
        self.assertTrue(ok)
        self.assertEqual(fake_session.auth, ("demo", "pass123"))

    def test_read_dry_run_table(self):
        self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
            "dry_run": True,
        })
        payload = self.connector.read({
            "mode": "table",
            "table": "incident",
            "query": "active=true",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["number"], "INC0001001")
        self.assertIn("sysparm_query=active%3Dtrue", payload["data"]["metadata"]["request"]["url"])

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_read_table_paginates_by_offset(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"result": [{"sys_id": "1", "number": "INC1"}]}, url="https://instance.service-now.com/api/now/table/incident?sysparm_limit=1"),
            FakeResponse(json_data={"result": [{"sys_id": "2", "number": "INC2"}]}, url="https://instance.service-now.com/api/now/table/incident?sysparm_limit=1&sysparm_offset=1"),
            FakeResponse(json_data={"result": []}, url="https://instance.service-now.com/api/now/table/incident?sysparm_limit=1&sysparm_offset=2"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
        }))

        payload = self.connector.read({
            "mode": "table",
            "table": "incident",
            "limit": 1,
            "max_pages": 5,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 3)
        self.assertTrue(payload["data"]["metadata"]["done"])
        self.assertEqual(fake_session.calls[1]["params"]["sysparm_offset"], 1)

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_read_record_by_sys_id(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"result": {"sys_id": "abc", "number": "INC0001"}}, url="https://instance.service-now.com/api/now/table/incident/abc")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
        }))
        payload = self.connector.read({"mode": "table", "table": "incident", "sys_id": "abc"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["sys_id"], "abc")

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_read_describe_uses_sys_dictionary(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"result": [
                {"name": "incident", "element": "number", "internal_type": "string"},
                {"name": "incident", "element": "short_description", "internal_type": "string"},
            ]}, url="https://instance.service-now.com/api/now/table/sys_dictionary")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
        }))
        payload = self.connector.read({"mode": "describe", "table": "incident"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["element"], "number")
        self.assertEqual(payload["data"]["metadata"]["table"], "incident")
        self.assertEqual(payload["data"]["metadata"]["scope"], "table_dictionary")

    def test_read_profile_merges_overrides_in_dry_run(self):
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
            "dry_run": True,
            "profiles": {
                "incidents": {
                    "mode": "table",
                    "table": "incident",
                    "fields": ["sys_id", "number"],
                    "limit": 5,
                }
            },
        }))
        payload = self.connector.read({"profile": "incidents", "limit": 1, "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "incidents")
        self.assertIn("sysparm_limit=1", payload["data"]["metadata"]["request"]["url"])

    def test_discover_lists_profiles_when_not_connected(self):
        connector = ServiceNowConnector()
        connector.config = {"profiles": {"incidents": {"table": "incident"}}}
        items = connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[0]["available_profiles"], ["incidents"])

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_test_uses_test_table(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"result": [{"sys_id": "1"}]}, url="https://instance.service-now.com/api/now/table/incident")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
            "test_table": "incident",
        }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["test_table"], "incident")

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_discover_returns_tables_and_describe(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"result": [
                {"name": "incident", "label": "Incident", "super_class": "task"},
                {"name": "alm_asset", "label": "Asset", "super_class": "cmdb"},
            ]}, url="https://instance.service-now.com/api/now/table/sys_db_object"),
            FakeResponse(json_data={"result": [
                {"name": "incident", "element": "number", "internal_type": "string"},
                {"name": "incident", "element": "short_description", "internal_type": "string"},
            ]}, url="https://instance.service-now.com/api/now/table/sys_dictionary"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
            "discover_tables": ["incident"],
        }))
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "tables_preview")
        self.assertEqual(items[1]["type"], "table_describe")
        self.assertEqual(items[1]["table"], "incident")

    @patch("connectors.cmms.servicenow.connector.requests.Session")
    def test_read_maps_429_to_rate_limit(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(
                status_code=429,
                json_data={"error": {"message": "Too many requests", "detail": "Slow down"}, "status": "failure"},
                headers={"Content-Type": "application/json", "Retry-After": "9"},
                reason="Too Many Requests",
            )
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
        }))
        payload = self.connector.read({"mode": "tables"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "9")

    def test_unknown_profile_returns_config_error(self):
        self.connector.connect({
            "auth_mode": "access_token",
            "base_url": "https://instance.service-now.com",
            "access_token": "secret-token",
            "dry_run": True,
            "profiles": {"known": {"table": "incident"}},
        })
        payload = self.connector.read({"profile": "missing", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")


if __name__ == "__main__":
    unittest.main()

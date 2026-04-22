import unittest
from unittest.mock import patch

from connectors.crm.salesforce.connector import SalesforceConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://example.my.salesforce.com/services/data/v61.0/query", reason="OK"):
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
        self.responses = list(responses or [])
        self.calls = []
        self.closed = False

    def request(self, method, url, params=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "timeout": timeout, "headers": dict(self.headers)})
        if not self.responses:
            raise AssertionError(f"unexpected request {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestSalesforceConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SalesforceConnector()

    def test_connect_dry_run_access_token(self):
        ok = self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["instance_url"], "https://trim.my.salesforce.com")
        self.assertEqual(self.connector.client["auth_mode"], "access_token")

    @patch("connectors.crm.salesforce.connector.requests.post")
    @patch("connectors.crm.salesforce.connector.requests.Session")
    def test_connect_username_password_fetches_token_and_preflights(self, mock_session_cls, mock_post):
        fake_session = FakeSession(responses=[
            FakeResponse(
                status_code=200,
                json_data=[{"version": "61.0", "label": "Spring '24"}],
                url="https://trim.my.salesforce.com/services/data/",
            )
        ])
        mock_session_cls.return_value = fake_session
        mock_post.return_value = FakeResponse(
            status_code=200,
            json_data={
                "access_token": "oauth-token",
                "instance_url": "https://trim.my.salesforce.com",
                "id": "https://login.salesforce.com/id/00D/005",
            },
            url="https://login.salesforce.com/services/oauth2/token",
        )

        ok = self.connector.connect({
            "auth_mode": "username_password",
            "login_host": "login.salesforce.com",
            "client_id": "client-id",
            "client_secret": "client-secret",
            "username": "demo@example.com",
            "password": "password123",
            "security_token": "tok123",
        })

        self.assertTrue(ok)
        self.assertEqual(fake_session.headers["Authorization"], "Bearer oauth-token")
        self.assertEqual(mock_post.call_args.kwargs["data"]["grant_type"], "password")
        self.assertEqual(mock_post.call_args.kwargs["data"]["password"], "password123tok123")
        self.assertEqual(fake_session.calls[0]["url"], "https://trim.my.salesforce.com/services/data/")

    def test_connect_access_token_requires_instance_url(self):
        ok = self.connector.connect({
            "auth_mode": "access_token",
            "access_token": "secret-token",
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_query(self):
        self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "dry_run": True,
        })
        payload = self.connector.read({
            "mode": "query",
            "soql": "SELECT Id, Name FROM Account LIMIT 1",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["Name"], "Demo Account")
        self.assertIn("q=SELECT+Id%2C+Name+FROM+Account+LIMIT+1", payload["data"]["metadata"]["request"]["url"])

    def test_read_rejects_mutating_soql(self):
        self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "dry_run": True,
        })
        payload = self.connector.read({"mode": "query", "soql": "DELETE FROM Account", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    @patch("connectors.crm.salesforce.connector.requests.Session")
    def test_read_query_follows_next_records_url(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={
                "totalSize": 2,
                "done": False,
                "records": [{"attributes": {"type": "Account"}, "Id": "001A", "Name": "Acme"}],
                "nextRecordsUrl": "/services/data/v61.0/query/01gNEXT",
            }, url="https://trim.my.salesforce.com/services/data/v61.0/query?q=SELECT+Id+FROM+Account"),
            FakeResponse(json_data={
                "totalSize": 2,
                "done": True,
                "records": [{"attributes": {"type": "Account"}, "Id": "001B", "Name": "Globex"}],
            }, url="https://trim.my.salesforce.com/services/data/v61.0/query/01gNEXT"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "connect_preflight": False,
        }))

        payload = self.connector.read({
            "mode": "query",
            "soql": "SELECT Id, Name FROM Account ORDER BY Name LIMIT 2",
            "max_pages": 2,
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertNotIn("attributes", payload["data"]["records"][0])
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertTrue(payload["data"]["metadata"]["done"])

    @patch("connectors.crm.salesforce.connector.requests.Session")
    def test_read_sobject_by_id(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"Id": "001A", "Name": "Acme", "attributes": {"type": "Account"}}, url="https://trim.my.salesforce.com/services/data/v61.0/sobjects/Account/001A")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "connect_preflight": False,
        }))
        payload = self.connector.read({"mode": "sobject", "object": "Account", "id": "001A"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["Id"], "001A")
        self.assertNotIn("attributes", payload["data"]["records"][0])
        self.assertEqual(payload["data"]["metadata"]["object"], "Account")
        self.assertEqual(payload["data"]["metadata"]["scope"], "record")

    def test_read_profile_merges_overrides_in_dry_run(self):
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "dry_run": True,
            "profiles": {
                "accounts": {
                    "mode": "query",
                    "soql": "SELECT Id, Name FROM Account LIMIT 5",
                    "max_pages": 2,
                }
            },
        }))
        payload = self.connector.read({"profile": "accounts", "max_pages": 1, "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "accounts")
        self.assertIn("SELECT+Id%2C+Name+FROM+Account+LIMIT+5", payload["data"]["metadata"]["request"]["url"])

    def test_discover_lists_profiles_when_not_connected(self):
        connector = SalesforceConnector()
        connector.config = {"profiles": {"accounts": {"mode": "query", "soql": "SELECT Id FROM Account LIMIT 1"}}}
        items = connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[0]["available_profiles"], ["accounts"])

    @patch("connectors.crm.salesforce.connector.requests.Session")
    def test_test_uses_limits_endpoint(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"DailyApiRequests": {"Max": 100000, "Remaining": 99800}}, url="https://trim.my.salesforce.com/services/data/v61.0/limits")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "connect_preflight": False,
        }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")

    @patch("connectors.crm.salesforce.connector.requests.Session")
    def test_discover_returns_sobjects_and_object_describe(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={
                "sobjects": [
                    {"name": "Account", "label": "Account", "queryable": True, "retrieveable": True, "custom": False},
                    {"name": "Case", "label": "Case", "queryable": True, "retrieveable": True, "custom": False},
                ]
            }, url="https://trim.my.salesforce.com/services/data/v61.0/sobjects"),
            FakeResponse(json_data={
                "fields": [
                    {"name": "Id", "label": "Record ID", "type": "id", "nillable": False, "filterable": True},
                    {"name": "Name", "label": "Name", "type": "string", "nillable": True, "filterable": True},
                ]
            }, url="https://trim.my.salesforce.com/services/data/v61.0/sobjects/Account/describe"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "discover_objects": ["Account"],
            "connect_preflight": False,
        }))
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "sobjects_preview")
        self.assertEqual(items[1]["type"], "object_describe")
        self.assertEqual(items[1]["object"], "Account")

    @patch("connectors.crm.salesforce.connector.requests.Session")
    def test_read_maps_429_to_rate_limit(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=429, json_data=[{"message": "slow down", "errorCode": "REQUEST_LIMIT_EXCEEDED"}], headers={"Content-Type": "application/json", "Retry-After": "7"}, reason="Too Many Requests")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "auth_mode": "access_token",
            "instance_url": "https://trim.my.salesforce.com",
            "access_token": "secret-token",
            "connect_preflight": False,
        }))
        payload = self.connector.read({"mode": "limits"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")


if __name__ == "__main__":
    unittest.main()

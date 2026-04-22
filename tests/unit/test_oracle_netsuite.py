import unittest
from unittest.mock import Mock, patch

from connectors.erp.oracle_netsuite.connector import OracleNetsuiteConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://123456.suitetalk.api.netsuite.com/services/rest/record/v1/customer", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text if text else ("" if json_data is None else __import__("json").dumps(json_data))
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


class TestOracleNetsuiteConnector(unittest.TestCase):
    def setUp(self):
        self.connector = OracleNetsuiteConnector()

    def test_connect_oauth2_with_access_token(self):
        ok = self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "token-abc",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["auth"]["mode"], "oauth2")

    @patch("connectors.erp.oracle_netsuite.connector.requests.post")
    def test_connect_oauth2_fetches_token(self, mock_post: Mock):
        mock_post.return_value = FakeResponse(json_data={"access_token": "oauth-token", "token_type": "Bearer"})
        ok = self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "client_id": "client-id",
            "client_secret": "client-secret",
            "scope": "rest_webservices",
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["auth"]["access_token"], "oauth-token")

    def test_connect_tba(self):
        ok = self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "tba",
            "consumer_key": "consumer-key",
            "consumer_secret": "consumer-secret",
            "token_key": "token-key",
            "token_secret": "token-secret",
            "realm": "123456_SB1",
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["auth"]["mode"], "tba")

    def test_read_dry_run_redacts_auth_header(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "super-secret",
        })
        payload = self.connector.read({
            "mode": "suiteql",
            "suiteql": "SELECT id FROM customer",
            "dry_run": True,
            "limit": 10,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"].get("Authorization"), "***")
        self.assertIn("limit=10", request["url"])

    def test_read_suiteql_pagination(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "token-abc",
            "suiteql_max_pages": 3,
        })
        responses = [
            FakeResponse(
                json_data={
                    "items": [{"id": "1"}],
                    "count": 1,
                    "offset": 0,
                    "hasMore": True,
                    "links": [{"rel": "next", "href": "https://123456.suitetalk.api.netsuite.com/services/rest/query/v1/suiteql?limit=1&offset=1"}],
                },
                url="https://123456.suitetalk.api.netsuite.com/services/rest/query/v1/suiteql?limit=1&offset=0",
            ),
            FakeResponse(
                json_data={
                    "items": [{"id": "2"}],
                    "count": 1,
                    "offset": 1,
                    "hasMore": False,
                },
                url="https://123456.suitetalk.api.netsuite.com/services/rest/query/v1/suiteql?limit=1&offset=1",
            ),
        ]
        calls = []

        def fake_request(method, url, headers=None, data=None, timeout=None):
            calls.append({"method": method, "url": url, "headers": headers, "data": data, "timeout": timeout})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({
            "mode": "suiteql",
            "suiteql": "SELECT id FROM customer ORDER BY id",
            "limit": 1,
            "max_pages": 2,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(payload["data"]["metadata"]["record_count"], 2)
        self.assertEqual(payload["data"]["metadata"]["request"]["headers"]["Authorization"], "***")
        self.assertEqual(calls[0]["headers"]["Prefer"], "transient")

    def test_read_rest_record_by_id(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "token-abc",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"id": "107", "companyName": "Acme"})
        payload = self.connector.read({"mode": "rest", "record_type": "customer", "id": "107"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["id"], "107")

    def test_test_uses_metadata_catalog(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "token-abc",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"items": [{"name": "customer"}]})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertIn("metadata-catalog", payload["data"]["records"][0]["path"])

    def test_discover_returns_profiles_and_schemas(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "token-abc",
            "profiles": {"customers": {"mode": "rest", "record_type": "customer"}},
            "discover_record_types": ["customer"],
        })
        responses = [
            FakeResponse(json_data={"items": [{"name": "customer"}, {"name": "salesOrder"}]}),
            FakeResponse(json_data={"properties": {"id": {"type": "string"}, "companyName": {"type": "string"}}}),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "metadata_catalog")
        self.assertEqual(items[2]["type"], "record_schema")
        self.assertEqual(items[2]["record_type"], "customer")

    def test_read_maps_429_to_rate_limit(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "oauth2",
            "access_token": "token-abc",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Content-Type": "application/json", "Retry-After": "7"}, reason="Too Many Requests")
        payload = self.connector.read({"mode": "rest", "record_type": "customer"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")

    def test_tba_signed_request_contains_oauth_header(self):
        self.connector.connect({
            "account_id": "123456_SB1",
            "auth_mode": "tba",
            "consumer_key": "consumer-key",
            "consumer_secret": "consumer-secret",
            "token_key": "token-key",
            "token_secret": "token-secret",
            "realm": "123456_SB1",
        })
        captured = {}

        def fake_request(method, url, headers=None, data=None, timeout=None):
            captured["headers"] = headers
            return FakeResponse(json_data={"items": [{"name": "customer"}]}, url=url)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({"mode": "rest", "path": "/services/rest/record/v1/metadata-catalog", "limit": 1})
        self.assertEqual(payload["status"], "ok")
        self.assertIn("OAuth", captured["headers"]["Authorization"])


if __name__ == "__main__":
    unittest.main()

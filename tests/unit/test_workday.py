import unittest
from unittest.mock import Mock, patch

from connectors.erp.workday.connector import WorkdayConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://impl.workday.com/ccx/api/v1/my_tenant/workers", reason="OK"):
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

    def request(self, method, url, params=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "headers": dict(headers or {}), "timeout": timeout})
        if not self.responses:
            raise AssertionError(f"unexpected request {method} {url}")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestWorkdayConnector(unittest.TestCase):
    def setUp(self):
        self.connector = WorkdayConnector()

    def test_connect_dry_run_access_token(self):
        ok = self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["api_base_url"], "https://impl.workday.com/ccx/api/v1/my_tenant")
        self.assertEqual(self.connector.client["access_token"], "secret-token")

    @patch("connectors.erp.workday.connector.requests.post")
    @patch("connectors.erp.workday.connector.requests.Session")
    def test_connect_client_credentials_fetches_token(self, mock_session_cls, mock_post: Mock):
        fake_session = FakeSession()
        mock_session_cls.return_value = fake_session
        mock_post.return_value = FakeResponse(
            status_code=200,
            json_data={"access_token": "oauth-token", "token_type": "Bearer"},
            url="https://impl.workday.com/ccx/oauth2/my_tenant/token",
        )

        ok = self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "client_credentials",
            "client_id": "client-id",
            "client_secret": "client-secret",
        })

        self.assertTrue(ok)
        self.assertEqual(fake_session.headers["Authorization"], "Bearer oauth-token")
        self.assertEqual(mock_post.call_args.kwargs["auth"], ("client-id", "client-secret"))
        self.assertEqual(mock_post.call_args.kwargs["data"]["grant_type"], "client_credentials")

    def test_connect_requires_tenant_when_api_base_url_not_provided(self):
        ok = self.connector.connect({
            "host": "https://impl.workday.com",
            "auth_mode": "access_token",
            "access_token": "secret-token",
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_collection(self):
        self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "resource_path": "workers",
            "dry_run": True,
        })
        payload = self.connector.read({
            "mode": "collection",
            "resource_path": "workers",
            "record_path": "data",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["descriptor"], "Demo Worker")
        self.assertIn("limit=100", payload["data"]["metadata"]["request"]["url"])

    def test_read_unknown_profile_returns_config_error(self):
        self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "profiles": {"workers": {"mode": "collection", "resource_path": "workers"}},
            "dry_run": True,
        })
        payload = self.connector.read({"profile": "missing", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    @patch("connectors.erp.workday.connector.requests.Session")
    def test_read_collection_paginates_offset_limit(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"data": [{"id": "1", "descriptor": "Alice"}, {"id": "2", "descriptor": "Bob"}]}),
            FakeResponse(json_data={"data": [{"id": "3", "descriptor": "Carol"}]}, url="https://impl.workday.com/ccx/api/v1/my_tenant/workers?limit=2&offset=2"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "resource_path": "workers",
            "record_path": "data",
        }))

        payload = self.connector.read({
            "mode": "collection",
            "resource_path": "workers",
            "record_path": "data",
            "limit": 2,
            "max_pages": 2,
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(fake_session.calls[1]["params"]["offset"], 2)

    @patch("connectors.erp.workday.connector.requests.Session")
    def test_read_collection_follows_next_path(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"data": [{"id": "1"}], "next": "/ccx/api/v1/my_tenant/workers?limit=1&offset=1"}),
            FakeResponse(json_data={"data": [{"id": "2"}], "next": None}, url="https://impl.workday.com/ccx/api/v1/my_tenant/workers?limit=1&offset=1"),
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "resource_path": "workers",
            "record_path": "data",
            "pagination_mode": "next",
        }))
        payload = self.connector.read({
            "mode": "collection",
            "resource_path": "workers",
            "record_path": "data",
            "limit": 1,
            "max_pages": 2,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(fake_session.calls[1]["url"], "https://impl.workday.com/ccx/api/v1/my_tenant/workers?limit=1&offset=1")

    @patch("connectors.erp.workday.connector.requests.Session")
    def test_read_resource_by_id(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"id": "123", "descriptor": "Alice Example"}, url="https://impl.workday.com/ccx/api/v1/my_tenant/workers/123")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "resource_path": "workers",
        }))
        payload = self.connector.read({"mode": "resource", "resource_path": "workers", "id": "123"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["id"], "123")

    @patch("connectors.erp.workday.connector.requests.Session")
    def test_test_uses_resource_path_when_present(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"data": [{"id": "1"}]})
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "resource_path": "workers",
        }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")

    def test_test_returns_configuration_only_when_no_concrete_path(self):
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "connect_preflight": False,
        }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["mode"], "configuration_only")

    @patch("connectors.erp.workday.connector.requests.Session")
    def test_discover_returns_profiles_and_resource_previews(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(json_data={"data": [{"id": "1", "descriptor": "Alice", "status": "A"}]})
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "discover_paths": ["workers"],
            "record_path": "data",
            "profiles": {"workers": {"mode": "collection", "resource_path": "workers"}},
        }))
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "resource_preview")
        self.assertIn("descriptor", items[1]["fields_preview"])

    @patch("connectors.erp.workday.connector.requests.Session")
    def test_read_maps_429_to_rate_limit(self, mock_session_cls):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Content-Type": "application/json", "Retry-After": "7"}, reason="Too Many Requests")
        ])
        mock_session_cls.return_value = fake_session
        self.assertTrue(self.connector.connect({
            "host": "https://impl.workday.com",
            "tenant": "my_tenant",
            "auth_mode": "access_token",
            "access_token": "secret-token",
            "resource_path": "workers",
        }))
        payload = self.connector.read({"mode": "collection", "resource_path": "workers"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")


if __name__ == "__main__":
    unittest.main()

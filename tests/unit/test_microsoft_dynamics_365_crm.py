import types
import unittest
from unittest.mock import patch

from connectors.crm.microsoft_dynamics_365_crm.connector import Dynamics365CRMConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://contoso.crm.dynamics.com/api/data/v9.2", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.headers = headers or {"Content-Type": "application/json"}
        self.url = url
        self.reason = reason

    def json(self):
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data


class FakeSession:
    def __init__(self, responses=None):
        self.headers = {}
        self.verify = True
        self.calls = []
        self._responses = list(responses or [])

    def request(self, method, url, params=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "headers": headers, "timeout": timeout})
        if not self._responses:
            raise AssertionError("No fake response configured")
        return self._responses.pop(0)

    def close(self):
        return None


class FakeMSALApp:
    def __init__(self, token_result):
        self.token_result = token_result
        self.calls = []

    def acquire_token_for_client(self, scopes):
        self.calls.append({"scopes": scopes})
        return self.token_result


class TestDynamics365CRMConnector(unittest.TestCase):
    def setUp(self):
        self.connector = Dynamics365CRMConnector()

    def _config(self, **extra):
        config = {
            "tenant_id": "tenant-123",
            "client_id": "client-123",
            "client_secret": "secret-123",
            "resource_url": "https://contoso.crm.dynamics.com",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["access_token"], "dry-run")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_connect_uses_msal_client_credentials(self, mock_session_cls):
        fake_session = FakeSession()
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )

        with patch("importlib.import_module", return_value=fake_msal):
            ok = self.connector.connect(self._config())

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(fake_app.calls[0]["scopes"], ["https://contoso.crm.dynamics.com/.default"])
        self.assertEqual(fake_session.headers["Authorization"], "Bearer token-abc")
        self.assertEqual(fake_session.headers["OData-Version"], "4.0")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_connect_allows_preissued_access_token(self, mock_session_cls):
        fake_session = FakeSession()
        mock_session_cls.return_value = fake_session
        ok = self.connector.connect({
            "resource_url": "https://contoso.crm.dynamics.com",
            "access_token": "token-abc",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["access_token"], "token-abc")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_connect_returns_false_when_token_missing(self, mock_session_cls):
        mock_session_cls.return_value = FakeSession()
        fake_app = FakeMSALApp({"error": "invalid_client", "error_description": "bad secret"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            ok = self.connector.connect(self._config())
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_builds_odata_query(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "entity": "accounts",
            "select": ["name", "accountnumber"],
            "filter": "statecode eq 0",
            "top": 5,
            "page_size": 5,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertIn("accounts", request["url"])
        self.assertIn("name%2Caccountnumber", request["url"])
        self.assertEqual(request["headers"]["Prefer"], "odata.maxpagesize=5")

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"entity": "accounts"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_read_follows_odata_next_link(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"accountid": "1", "name": "Acme 1"}], "@odata.nextLink": "https://contoso.crm.dynamics.com/api/data/v9.2/accounts?$skiptoken=abc"}),
            FakeResponse(json_data={"value": [{"accountid": "2", "name": "Acme 2"}]}, url="https://contoso.crm.dynamics.com/api/data/v9.2/accounts?$skiptoken=abc"),
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config()))

        payload = self.connector.read({"entity": "accounts", "top": 1, "max_pages": 5, "page_size": 1})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(fake_session.calls[0]["headers"]["Prefer"], "odata.maxpagesize=1")
        self.assertIsNone(fake_session.calls[1]["headers"])

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_test_uses_whoami(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"BusinessUnitId": "bu-1", "OrganizationId": "org-1", "UserId": "user-1"}, url="https://contoso.crm.dynamics.com/api/data/v9.2/WhoAmI")
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config()))

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")
        self.assertEqual(payload["data"]["records"][0]["organization_id"], "org-1")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_discover_combines_service_document_entity_definitions_and_attributes(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"name": "accounts", "kind": "EntitySet", "url": "accounts"}]}),
            FakeResponse(json_data={"value": [{"LogicalName": "account", "SchemaName": "Account", "EntitySetName": "accounts", "PrimaryIdAttribute": "accountid", "PrimaryNameAttribute": "name", "DisplayName": {"UserLocalizedLabel": {"Label": "Account"}}}]}),
            FakeResponse(json_data={"value": [{"LogicalName": "name", "SchemaName": "Name", "AttributeType": "String", "RequiredLevel": {"Value": "None"}, "IsValidForRead": True, "Targets": []}]}, url="https://contoso.crm.dynamics.com/api/data/v9.2/EntityDefinitions(LogicalName='account')/Attributes"),
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config(discover_entities=["account"])))

        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "service_document")
        self.assertEqual(items[1]["type"], "entity_definitions")
        self.assertEqual(items[2]["type"], "entity_attributes")
        self.assertEqual(items[1]["entities_preview"][0]["logical_name"], "account")
        self.assertEqual(items[2]["attributes_preview"][0]["logical_name"], "name")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_read_maps_http_429_to_rate_limit(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Retry-After": "9"}, reason="Too Many Requests")
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config()))

        payload = self.connector.read({"entity": "accounts"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "9")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_connect_preflight_uses_whoami(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"BusinessUnitId": "bu-1", "OrganizationId": "org-1", "UserId": "user-1"}, url="https://contoso.crm.dynamics.com/api/data/v9.2/WhoAmI")
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config(connect_preflight=True)))
        self.assertEqual(fake_session.calls[0]["url"], "https://contoso.crm.dynamics.com/api/data/v9.2/WhoAmI")

    @patch("connectors.crm.microsoft_dynamics_365_crm.connector.requests.Session")
    def test_read_supports_profiles(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"accountid": "1", "name": "Acme 1"}]})
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config(profiles={"active_accounts": {"entity": "accounts", "filter": "statecode eq 0", "top": 1}})))

        payload = self.connector.read({"profile": "active_accounts"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "active_accounts")

    def test_test_returns_last_connect_error(self):
        self.connector._last_connect_error = {"code": "auth_error", "message": "bad token", "details": {"status_code": 401}}
        payload = self.connector.test()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_discover_returns_profiles_when_not_connected(self):
        self.connector.config = {"profiles": {"active_accounts": {"entity": "accounts"}}}
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")


if __name__ == "__main__":
    unittest.main()

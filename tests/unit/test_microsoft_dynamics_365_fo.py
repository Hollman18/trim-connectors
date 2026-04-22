import types
import unittest
from unittest.mock import patch

from connectors.erp.microsoft_dynamics_365_fo.connector import MicrosoftDynamics365FoConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://contoso.operations.dynamics.com/data", reason="OK"):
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

    def request(self, method, url, params=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "timeout": timeout})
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


class TestMicrosoftDynamics365FoConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MicrosoftDynamics365FoConnector()

    def _config(self, **extra):
        config = {
            "tenant_id": "tenant-123",
            "client_id": "client-123",
            "client_secret": "secret-123",
            "resource_url": "https://contoso.operations.dynamics.com",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["access_token"], "dry-run")

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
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
        self.assertEqual(fake_app.calls[0]["scopes"], ["https://contoso.operations.dynamics.com/.default"])
        self.assertEqual(fake_session.headers["Authorization"], "Bearer token-abc")

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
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

    def test_read_dry_run_builds_company_filter(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "entity": "CustomersV3",
            "select": ["CustomerAccount", "dataAreaId"],
            "company": "usmf",
            "top": 5,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request_url = payload["data"]["metadata"]["request"]["url"]
        self.assertIn("CustomersV3", request_url)
        self.assertIn("cross-company=true", request_url)
        self.assertIn("dataAreaId", request_url)

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"entity": "CustomersV3"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
    def test_read_follows_odata_next_link(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"CustomerAccount": "US-001"}], "@odata.nextLink": "https://contoso.operations.dynamics.com/data/CustomersV3?$skip=1"}),
            FakeResponse(json_data={"value": [{"CustomerAccount": "US-002"}]}, url="https://contoso.operations.dynamics.com/data/CustomersV3?$skip=1"),
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config()))

        payload = self.connector.read({"entity": "CustomersV3", "top": 1, "max_pages": 5})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
    def test_test_reads_service_root(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"name": "CustomersV3", "kind": "EntitySet"}, {"name": "VendorsV2", "kind": "EntitySet"}]})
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
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")
        self.assertIn("CustomersV3", payload["data"]["records"][0]["entity_sets_preview"])

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
    def test_discover_combines_service_document_and_metadata(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"name": "CustomersV3", "kind": "EntitySet", "url": "CustomersV3"}]}),
            FakeResponse(json_data={"value": [{"Name": "CustomersV3", "IsPublic": True, "Label": "Customers", "DataSource": "CustTable"}]}, url="https://contoso.operations.dynamics.com/Metadata/DataEntities"),
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config()))

        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "service_document")
        self.assertEqual(items[1]["type"], "rest_metadata")
        self.assertEqual(items[1]["entities_preview"][0]["name"], "CustomersV3")

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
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

        payload = self.connector.read({"entity": "CustomersV3"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "9")

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
    def test_connect_preflight_hits_service_root(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"name": "CustomersV3", "kind": "EntitySet"}]})
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config(connect_preflight=True)))
        self.assertEqual(fake_session.calls[0]["url"], "https://contoso.operations.dynamics.com/data")

    @patch("connectors.erp.microsoft_dynamics_365_fo.connector.requests.Session")
    def test_read_supports_profiles(self, mock_session_cls):
        fake_session = FakeSession([
            FakeResponse(json_data={"value": [{"CustomerAccount": "US-001", "dataAreaId": "usmf"}]})
        ])
        mock_session_cls.return_value = fake_session
        fake_app = FakeMSALApp({"access_token": "token-abc", "token_type": "Bearer"})
        fake_msal = types.SimpleNamespace(
            ConfidentialClientApplication=lambda client_id, authority, client_credential: fake_app
        )
        with patch("importlib.import_module", return_value=fake_msal):
            self.assertTrue(self.connector.connect(self._config(profiles={"customers_usmf": {"entity": "CustomersV3", "company": "usmf", "top": 1}})))

        payload = self.connector.read({"profile": "customers_usmf"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "customers_usmf")
        self.assertEqual(payload["data"]["metadata"]["company"], "usmf")

    def test_test_returns_last_connect_error(self):
        self.connector._last_connect_error = {"code": "auth_error", "message": "bad token", "details": {"status_code": 401}}
        payload = self.connector.test()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_discover_returns_profiles_when_not_connected(self):
        self.connector.config = {"profiles": {"customers_usmf": {"entity": "CustomersV3"}}}
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")


if __name__ == "__main__":
    unittest.main()

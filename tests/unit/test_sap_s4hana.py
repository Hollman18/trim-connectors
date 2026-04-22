import types
import unittest
from unittest.mock import Mock, patch

from connectors.erp.sap_s4hana.connector import SAPS4HANAConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://sap.example.com/test", reason="OK"):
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


class FakeRFCConnection:
    def __init__(self, result=None):
        self.calls = []
        self._result = result or {"ECHOTEXT": "trim-connectors", "RESPTEXT": "OK"}

    def call(self, function_name, **params):
        self.calls.append((function_name, params))
        return dict(self._result)

    def close(self):
        return None


class TestSAPS4HANAConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SAPS4HANAConnector()

    def test_connect_odata_basic(self):
        ok = self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
            "auth_mode": "basic",
            "username": "trim",
            "password": "secret",
            "sap_client": "100",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.transport, "odata")
        self.assertEqual(self.connector._driver_name, "requests")
        self.assertEqual(self.connector.client["session"].headers["sap-client"], "100")

    def test_connect_odata_rejects_invalid_base_url(self):
        ok = self.connector.connect({"transport": "odata", "base_url": "sap.example.com"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    @patch("connectors.erp.sap_s4hana.connector.requests.post")
    def test_connect_odata_supports_oauth_client_credentials(self, mock_post: Mock):
        mock_post.return_value = FakeResponse(json_data={"access_token": "oauth-token"})
        ok = self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "auth_mode": "oauth2_client_credentials",
            "token_url": "https://auth.example.com/oauth/token",
            "client_id": "client-id",
            "client_secret": "client-secret",
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.client["session"].headers["Authorization"], "Bearer oauth-token")

    def test_read_odata_dry_run(self):
        self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
            "auth_mode": "bearer",
            "access_token": "super-secret",
        })
        payload = self.connector.read({"dry_run": True, "path": "A_BusinessPartner", "$top": 10})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"]["Authorization"], "***")
        self.assertEqual(request["params"]["$top"], 10)

    def test_read_odata_profile_and_pagination(self):
        ok = self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
            "auth_mode": "none",
            "profiles": {
                "business_partners": {
                    "path": "A_BusinessPartner",
                    "params": {"$top": 2},
                    "pagination": {"strategy": "odata_next_link", "max_pages": 2}
                }
            },
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(json_data={"value": [{"BusinessPartner": "1000"}], "@odata.nextLink": "A_BusinessPartner?$skiptoken=NEXT"}),
            FakeResponse(json_data={"value": [{"BusinessPartner": "1001"}]}, url="https://sap.example.com/sap/opu/odata/sap/API_BUSINESS_PARTNER/A_BusinessPartner?$skiptoken=NEXT"),
        ]
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append({"method": method, "url": url, "kwargs": kwargs})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({"profile": "business_partners"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["profile"], "business_partners")
        self.assertTrue(calls[0]["url"].endswith("/A_BusinessPartner"))
        self.assertIn("$top", calls[0]["kwargs"]["params"])
        self.assertEqual(calls[1]["kwargs"]["params"], None)

    def test_test_odata_uses_metadata_endpoint(self):
        self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
            "auth_mode": "none",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(
            headers={"Content-Type": "application/xml"},
            text="<edmx:Edmx><DataServices></DataServices></edmx:Edmx>",
        )
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["path"], "$metadata")

    def test_discover_odata_returns_profiles_and_metadata(self):
        self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
            "auth_mode": "none",
            "profiles": {"bp": {"path": "A_BusinessPartner"}},
        })
        responses = [
            FakeResponse(json_data={"value": [{"name": "A_BusinessPartner"}]}),
            FakeResponse(headers={"Content-Type": "application/xml"}, text="<Schema><EntityType/><EntitySet/></Schema>"),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "service_document")
        self.assertEqual(items[2]["type"], "metadata")

    def test_http_error_mapping_returns_auth_error(self):
        self.connector.connect({
            "transport": "odata",
            "base_url": "https://sap.example.com",
            "auth_mode": "none",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=401, text="unauthorized", reason="Unauthorized")
        payload = self.connector.read({"path": "A_BusinessPartner"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_connect_rfc_uses_pyrfc(self):
        fake_conn = FakeRFCConnection()
        fake_module = types.SimpleNamespace(Connection=lambda **kwargs: fake_conn)
        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({
                "transport": "rfc",
                "ashost": "sap.internal",
                "sysnr": "00",
                "client": "100",
                "user": "trim",
                "passwd": "secret",
            })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.transport, "rfc")
        self.assertEqual(self.connector._driver_name, "pyrfc")

    def test_connect_rfc_missing_pyrfc_returns_false(self):
        with patch("importlib.import_module", side_effect=ModuleNotFoundError("pyrfc")):
            ok = self.connector.connect({
                "transport": "rfc",
                "ashost": "sap.internal",
                "sysnr": "00",
                "client": "100",
                "user": "trim",
                "passwd": "secret",
            })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_rfc_executes_function(self):
        fake_conn = FakeRFCConnection(result={"ECHOTEXT": "hello", "RESPTEXT": "OK"})
        self.connector.client = fake_conn
        self.connector.connected = True
        self.connector.transport = "rfc"
        self.connector.source(host="sap.internal", source_type="erp", vendor="sap", extra={"transport": "rfc"})
        payload = self.connector.read({"function": "STFC_CONNECTION", "params": {"REQUTEXT": "hello"}})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(fake_conn.calls[0][0], "STFC_CONNECTION")
        self.assertEqual(payload["data"]["metadata"]["function"], "STFC_CONNECTION")

    def test_test_rfc_executes_test_function(self):
        fake_conn = FakeRFCConnection(result={"ECHOTEXT": "trim-connectors", "RESPTEXT": "OK"})
        self.connector.client = fake_conn
        self.connector.connected = True
        self.connector.transport = "rfc"
        self.connector.config = {}
        self.connector.source(host="sap.internal", source_type="erp", vendor="sap", extra={"transport": "rfc"})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["transport"], "rfc")
        self.assertEqual(fake_conn.calls[0][0], "STFC_CONNECTION")

    def test_discover_rfc_returns_allowed_functions_and_limitations(self):
        self.connector.connected = True
        self.connector.transport = "rfc"
        self.connector.client = FakeRFCConnection()
        self.connector.config = {"allowed_functions": ["STFC_CONNECTION", "BAPI_USER_GET_DETAIL"]}
        self.connector.source(host="sap.internal", source_type="erp", vendor="sap", extra={"transport": "rfc"})
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "allowed_functions")
        self.assertEqual(items[1]["type"], "limitations")

    def test_connect_preflight_rfc_calls_test_function(self):
        fake_conn = FakeRFCConnection()
        fake_module = types.SimpleNamespace(Connection=lambda **kwargs: fake_conn)
        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({
                "transport": "rfc",
                "ashost": "sap.internal",
                "sysnr": "00",
                "client": "100",
                "user": "trim",
                "passwd": "secret",
                "connect_preflight": True,
            })
        self.assertTrue(ok)
        self.assertEqual(fake_conn.calls[0][0], "STFC_CONNECTION")

    def test_test_returns_last_connect_error(self):
        self.connector._last_connect_error = {"code": "auth_error", "message": "bad auth", "details": {"status_code": 401}}
        payload = self.connector.test()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")


if __name__ == "__main__":
    unittest.main()

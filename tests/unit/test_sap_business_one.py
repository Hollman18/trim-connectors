import unittest
from unittest.mock import Mock, patch

from connectors.erp.sap_business_one.connector import SAPBusinessOneConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://sapb1.example.com/b1s/v2/test", reason="OK"):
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


class TestSAPBusinessOneConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SAPBusinessOneConnector()

    def test_connect_service_layer_login(self):
        with patch("connectors.erp.sap_business_one.connector.requests.Session.post") as mock_post:
            mock_post.return_value = FakeResponse(json_data={"SessionId": "abc123", "SessionTimeout": 30, "Version": "10.0"})
            ok = self.connector.connect({
                "base_url": "https://sapb1.example.com:50000",
                "service_path": "/b1s/v2",
                "auth_mode": "service_layer_login",
                "company_db": "SBODEMOUS",
                "username": "manager",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.auth_mode, "service_layer_login")
        self.assertEqual(self.connector._driver_name, "requests")
        self.assertEqual(self.connector.client["session_info"]["company_db"], "SBODEMOUS")

    def test_connect_session_cookie_auth(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
            "route_id": ".node1",
        })
        self.assertTrue(ok)
        session = self.connector.client["session"]
        self.assertEqual(session.cookies.get("B1SESSION"), "session-123")
        self.assertEqual(session.cookies.get("ROUTEID"), ".node1")

    def test_connect_rejects_invalid_base_url(self):
        ok = self.connector.connect({
            "base_url": "sapb1.example.com:50000",
            "auth_mode": "none",
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_dry_run_redacts_sensitive_headers(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "bearer",
            "access_token": "super-secret-token",
        })
        self.assertTrue(ok)
        payload = self.connector.read({"dry_run": True, "path": "BusinessPartners", "$top": 10})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"]["Authorization"], "***")
        self.assertEqual(request["params"]["$top"], 10)

    def test_read_profile_with_pagination(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
            "profiles": {
                "business_partners": {
                    "path": "BusinessPartners",
                    "params": {"$top": 2},
                    "pagination": {"strategy": "odata_next_link", "max_pages": 2}
                }
            }
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(json_data={"value": [{"CardCode": "C001"}], "@odata.nextLink": "BusinessPartners?$skiptoken=NEXT"}),
            FakeResponse(json_data={"value": [{"CardCode": "C002"}]}, url="https://sapb1.example.com:50000/b1s/v2/BusinessPartners?$skiptoken=NEXT"),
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
        self.assertTrue(calls[0]["url"].endswith("/BusinessPartners"))
        self.assertIn("$top", calls[0]["kwargs"]["params"])
        self.assertEqual(calls[1]["kwargs"]["params"], None)

    def test_read_supports_post_action(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
        })
        self.assertTrue(ok)
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"value": [{"DocEntry": 1}]})
        payload = self.connector.read({
            "method": "POST",
            "path": "SQLQueries('Q1')/List",
            "json": {"ParamList": "DocEntry=1"},
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["DocEntry"], 1)

    def test_test_uses_metadata_endpoint(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
        })
        self.assertTrue(ok)
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(
            headers={"Content-Type": "application/xml"},
            text="<edmx:Edmx><DataServices></DataServices></edmx:Edmx>",
        )
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["path"], "$metadata")

    def test_test_supports_dry_run(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
            "dry_run": True,
        })
        self.assertTrue(ok)
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["mode"], "dry_run")

    def test_discover_returns_profiles_service_document_and_metadata(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
            "profiles": {"bp": {"path": "BusinessPartners"}},
        })
        self.assertTrue(ok)
        responses = [
            FakeResponse(json_data={"value": [{"name": "BusinessPartners"}, {"name": "Items"}]}),
            FakeResponse(headers={"Content-Type": "application/xml"}, text="<Schema><EntityType/><EntitySet/><Action/></Schema>"),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "service_document")
        self.assertEqual(items[2]["type"], "metadata")

    def test_http_401_maps_to_auth_error(self):
        ok = self.connector.connect({
            "base_url": "https://sapb1.example.com:50000",
            "auth_mode": "session",
            "session_id": "session-123",
        })
        self.assertTrue(ok)
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=401, text="unauthorized", reason="Unauthorized")
        payload = self.connector.read({"path": "BusinessPartners"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_disconnect_logs_out_when_service_layer_login(self):
        with patch("connectors.erp.sap_business_one.connector.requests.Session.post") as mock_post:
            mock_post.side_effect = [
                FakeResponse(json_data={"SessionId": "abc123", "SessionTimeout": 30, "Version": "10.0"}),
                FakeResponse(status_code=204, text="", headers={"Content-Type": "text/plain"}),
            ]
            ok = self.connector.connect({
                "base_url": "https://sapb1.example.com:50000",
                "auth_mode": "service_layer_login",
                "company_db": "SBODEMOUS",
                "username": "manager",
                "password": "secret",
            })
            self.assertTrue(ok)
            self.connector.disconnect()
        self.assertEqual(mock_post.call_count, 2)

    def test_connect_service_layer_login_requires_json_object(self):
        with patch("connectors.erp.sap_business_one.connector.requests.Session.post") as mock_post:
            mock_post.return_value = FakeResponse(json_data=[{"SessionId": "abc123"}])
            ok = self.connector.connect({
                "base_url": "https://sapb1.example.com:50000",
                "auth_mode": "service_layer_login",
                "company_db": "SBODEMOUS",
                "username": "manager",
                "password": "secret",
            })
        self.assertFalse(ok)

    def test_connect_preflight_uses_healthcheck(self):
        calls = []
        with patch("connectors.erp.sap_business_one.connector.requests.Session.post") as mock_post, patch(
            "connectors.erp.sap_business_one.connector.requests.Session.request"
        ) as mock_request:
            mock_post.return_value = FakeResponse(json_data={"SessionId": "abc123", "SessionTimeout": 30, "Version": "10.0"})
            mock_request.side_effect = lambda method, url, **kwargs: calls.append({"method": method, "url": url}) or FakeResponse(headers={"Content-Type": "application/xml"}, text="<edmx:Edmx/>")
            ok = self.connector.connect({
                "base_url": "https://sapb1.example.com:50000",
                "auth_mode": "service_layer_login",
                "company_db": "SBODEMOUS",
                "username": "manager",
                "password": "secret",
                "connect_preflight": True,
            })
        self.assertTrue(ok)
        self.assertEqual(calls[0]["method"], "GET")
        self.assertTrue(calls[0]["url"].endswith("/$metadata"))

    def test_test_returns_last_connect_error(self):
        self.connector._last_connect_error = {"code": "auth_error", "message": "bad login", "details": {"status_code": 401}}
        payload = self.connector.test()
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")
        self.assertEqual(payload["error"]["message"], "bad login")


if __name__ == "__main__":
    unittest.main()

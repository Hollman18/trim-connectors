import unittest

from connectors.erp.oracle_ebs.connector import OracleEBSConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None, url="https://ebs.example.com/webservices/rest/orders", reason="OK"):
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


class TestOracleEBSConnector(unittest.TestCase):
    def setUp(self):
        self.connector = OracleEBSConnector()

    def test_connect_basic_rest(self):
        ok = self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "rest",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.auth_mode, "basic")
        self.assertEqual(self.connector.primary_mode, "rest")

    def test_read_dry_run_redacts_auth_header(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "bearer",
            "access_token": "super-secret",
            "primary_mode": "rest",
        })
        payload = self.connector.read({
            "mode": "rest",
            "path": "/webservices/rest/xx/orders",
            "dry_run": True,
            "limit": 10,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        request = payload["data"]["metadata"]["request"]
        self.assertEqual(request["headers"].get("Authorization"), "***")
        self.assertIn("/webservices/rest/xx/orders", request["url"])

    def test_read_rest_pagination_next_link(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "rest",
        })
        responses = [
            FakeResponse(
                json_data={
                    "items": [{"id": "1"}],
                    "links": [{"rel": "next", "href": "https://ebs.example.com/webservices/rest/orders?limit=1&offset=1"}],
                    "hasMore": True,
                },
                url="https://ebs.example.com/webservices/rest/orders?limit=1&offset=0",
            ),
            FakeResponse(
                json_data={
                    "items": [{"id": "2"}],
                    "hasMore": False,
                },
                url="https://ebs.example.com/webservices/rest/orders?limit=1&offset=1",
            ),
        ]
        calls = []

        def fake_request(method, url, headers=None, data=None, timeout=None):
            calls.append({"method": method, "url": url, "headers": headers, "data": data, "timeout": timeout})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({
            "mode": "rest",
            "path": "/webservices/rest/orders",
            "limit": 1,
            "max_pages": 2,
            "pagination": {"strategy": "next_link"},
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["metadata"]["pages_fetched"], 2)
        self.assertEqual(calls[0]["method"], "GET")

    def test_read_rest_auto_parses_xml(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "rest",
        })
        xml_response = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<orders>
  <order>
    <orderNumber>1001</orderNumber>
    <status>BOOKED</status>
  </order>
</orders>"""
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(text=xml_response, headers={"Content-Type": "application/xml"})
        payload = self.connector.read({
            "mode": "rest",
            "path": "/webservices/rest/xx/orders.xml",
            "response_mode": "auto",
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["xml_root"], "orders")
        self.assertEqual(payload["data"]["records"][0]["tag"], "order")
        self.assertEqual(payload["data"]["records"][0]["children"]["orderNumber"]["text"], "1001")

    def test_read_soap_builds_envelope_and_parses_xml(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "soap",
        })
        captured = {}
        soap_response = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<soapenv:Envelope xmlns:soapenv=\"http://schemas.xmlsoap.org/soap/envelope/\">
  <soapenv:Body>
    <getOrderResponse>
      <orderNumber>1001</orderNumber>
      <status>BOOKED</status>
    </getOrderResponse>
  </soapenv:Body>
</soapenv:Envelope>"""

        def fake_request(method, url, headers=None, data=None, timeout=None):
            captured["method"] = method
            captured["url"] = url
            captured["headers"] = headers
            captured["data"] = data
            return FakeResponse(text=soap_response, headers={"Content-Type": "text/xml"}, url=url)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({
            "mode": "soap",
            "path": "/webservices/SOAProvider/plsql/xx_order_service/",
            "soap_action": "getOrder",
            "soap_operation": "getOrder",
            "soap_params": {"orderNumber": "1001"},
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertIn("<getOrder>", captured["data"])
        self.assertEqual(captured["headers"]["SOAPAction"], "getOrder")
        response_record = payload["data"]["records"][0]
        self.assertEqual(response_record["tag"], "getOrderResponse")
        self.assertEqual(response_record["children"]["orderNumber"]["text"], "1001")

    def test_test_uses_configured_rest_path(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "rest",
            "test_path": "/webservices/rest/xx/health",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"status": "UP"})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["path"], "/webservices/rest/xx/health")

    def test_discover_returns_profiles_rest_and_wsdl(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "rest",
            "discover_rest_paths": ["/webservices/rest/xx/orders"],
            "wsdl_path": "/webservices/SOAProvider/plsql/xx_order_service/?WSDL",
            "profiles": {
                "orders": {"mode": "rest", "path": "/webservices/rest/xx/orders"},
            },
        })
        wsdl = """<definitions xmlns:wsdl=\"http://schemas.xmlsoap.org/wsdl/\"><wsdl:service name=\"OrderService\"/><wsdl:portType name=\"OrderPort\"><wsdl:operation name=\"getOrder\"/></wsdl:portType></definitions>"""
        responses = [
            FakeResponse(json_data={"items": [{"name": "orders"}]}),
            FakeResponse(text=wsdl, headers={"Content-Type": "text/xml"}),
        ]
        self.connector.client["session"].request = lambda *args, **kwargs: responses.pop(0)
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "rest_endpoint")
        self.assertEqual(items[2]["type"], "wsdl")
        self.assertEqual(items[2]["operation_count"], 1)

    def test_read_maps_429_to_rate_limit(self):
        self.connector.connect({
            "base_url": "https://ebs.example.com",
            "auth_mode": "basic",
            "username": "apps",
            "password": "secret",
            "primary_mode": "rest",
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(status_code=429, json_data={"error": "slow down"}, headers={"Content-Type": "application/json", "Retry-After": "7"}, reason="Too Many Requests")
        payload = self.connector.read({"mode": "rest", "path": "/webservices/rest/xx/orders"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")


if __name__ == "__main__":
    unittest.main()

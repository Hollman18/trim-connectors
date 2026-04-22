import unittest

from connectors.erp.acumatica.connector import AcumaticaConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_payload=None, text="", headers=None, url="https://erp.example.com/entity"):
        self.status_code = status_code
        self._json_payload = json_payload
        self.text = text or ("" if json_payload is None else "json")
        self.headers = headers or {"Content-Type": "application/json"}
        self.url = url
        self.reason = "OK" if status_code < 400 else "ERR"

    def json(self):
        if self._json_payload is None:
            raise ValueError("no json")
        return self._json_payload


class FakeSession:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.headers = {}
        self.verify = True
        self.calls = []
        self.closed = False

    def request(self, method, url, headers=None, data=None, timeout=None):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "data": data, "timeout": timeout})
        response = self.responses.pop(0)
        return response

    def post(self, url, timeout=None):
        self.calls.append({"method": "POST", "url": url, "headers": {}, "data": None, "timeout": timeout})
        return FakeResponse(status_code=204, json_payload={})

    def close(self):
        self.closed = True


class TestAcumaticaConnector(unittest.TestCase):
    def setUp(self):
        self.connector = AcumaticaConnector()

    def test_connect_dry_run(self):
        ok = self.connector.connect({
            "base_url": "https://erp.example.com",
            "username": "admin",
            "password": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)

    def test_connect_live_logs_in(self):
        session = FakeSession(responses=[FakeResponse(status_code=204, json_payload={})])
        import requests
        original = requests.Session
        requests.Session = lambda: session
        try:
            ok = self.connector.connect({
                "base_url": "https://erp.example.com",
                "username": "admin",
                "password": "secret",
                "company": "TenantA",
            })
        finally:
            requests.Session = original
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(session.calls[0]["method"], "POST")
        self.assertIn("/entity/auth/login", session.calls[0]["url"])

    def test_read_dry_run_entity(self):
        self.connector.connect({
            "base_url": "https://erp.example.com",
            "username": "admin",
            "password": "secret",
            "dry_run": True,
        })
        payload = self.connector.read({"dry_run": True, "mode": "entity", "endpoint": "Default", "version": "22.200.001", "record": "Customer"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["request"]["query_trace"]["mode"], "entity")

    def test_read_live_entity_list(self):
        session = FakeSession(responses=[FakeResponse(status_code=204, json_payload={}), FakeResponse(json_payload=[{"id": 1, "CustomerID": {"value": "C0001"}}], url="https://erp.example.com/entity/Default/22.200.001/Customer")])
        import requests
        original = requests.Session
        requests.Session = lambda: session
        try:
            self.assertTrue(self.connector.connect({
                "base_url": "https://erp.example.com",
                "username": "admin",
                "password": "secret",
            }))
            payload = self.connector.read({"mode": "entity", "endpoint": "Default", "version": "22.200.001", "record": "Customer"})
        finally:
            requests.Session = original
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["CustomerID"]["value"], "C0001")
        self.assertEqual(payload["data"]["metadata"]["record_count"], 1)

    def test_read_live_odata(self):
        session = FakeSession(responses=[FakeResponse(status_code=204, json_payload={}), FakeResponse(json_payload={"value": [{"OrderNbr": "SO001"}]}, url="https://erp.example.com/odata/SalesOrder")])
        import requests
        original = requests.Session
        requests.Session = lambda: session
        try:
            self.assertTrue(self.connector.connect({"base_url": "https://erp.example.com", "username": "admin", "password": "secret"}))
            payload = self.connector.read({"mode": "odata", "entity_set": "SalesOrder"})
        finally:
            requests.Session = original
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["OrderNbr"], "SO001")

    def test_mutation_guardrail_blocks_post(self):
        self.connector.connect({
            "base_url": "https://erp.example.com",
            "username": "admin",
            "password": "secret",
            "dry_run": True,
        })
        payload = self.connector.read({"dry_run": True, "mode": "raw", "path": "/entity/Default/22.200.001/Customer", "method": "POST"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_profile_support(self):
        self.connector.connect({
            "base_url": "https://erp.example.com",
            "username": "admin",
            "password": "secret",
            "dry_run": True,
            "profiles": {
                "customers": {
                    "mode": "entity",
                    "endpoint": "Default",
                    "version": "22.200.001",
                    "record": "Customer",
                    "params": {"$top": 10},
                }
            }
        })
        payload = self.connector.read({"dry_run": True, "profile": "customers"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "customers")

    def test_discover_live_lists_entity_and_odata(self):
        session = FakeSession(responses=[
            FakeResponse(status_code=204, json_payload={}),
            FakeResponse(json_payload=[{"name": "Default", "version": "22.200.001"}], url="https://erp.example.com/entity"),
            FakeResponse(json_payload={"value": [{"name": "SalesOrder"}]}, url="https://erp.example.com/odata"),
        ])
        import requests
        original = requests.Session
        requests.Session = lambda: session
        try:
            self.assertTrue(self.connector.connect({"base_url": "https://erp.example.com", "username": "admin", "password": "secret"}))
            items = self.connector.discover()
        finally:
            requests.Session = original
        self.assertEqual(items[1]["type"], "notes")
        self.assertEqual(items[2]["type"], "entity_endpoints")
        self.assertEqual(items[3]["type"], "odata_endpoints")


if __name__ == "__main__":
    unittest.main()

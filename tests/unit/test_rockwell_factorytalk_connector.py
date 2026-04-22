import unittest
from unittest.mock import patch

from connectors.scada.rockwell_factorytalk.connector import RockwellFactoryTalkConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://factorytalk.local/piwebapi/test", reason="OK"):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text if text else ("" if json_data is None else __import__("json").dumps(json_data))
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


class FakeSession:
    def __init__(self, responses=None):
        self.headers = {}
        self.verify = True
        self.auth = None
        self.responses = list(responses or [])
        self.calls = []
        self.closed = False

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        if not self.responses:
            raise AssertionError("unexpected request")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class TestRockwellFactoryTalkConnector(unittest.TestCase):
    def setUp(self):
        self.connector = RockwellFactoryTalkConnector()

    def test_connect_accepts_factorytalk_aliases(self):
        ok = self.connector.connect({
            "historian_base_url": "https://factorytalk.local",
            "factorytalk_family": "factorytalk_historian",
            "auth_mode": "basic",
            "username": "demo",
            "password": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector.config["base_url"], "https://factorytalk.local")
        self.assertEqual(self.connector.config["factorytalk_family"], "historian_se")
        self.assertEqual(self.connector._last_source["vendor"], "rockwell_automation")
        self.assertEqual(self.connector._last_source["product"], "factorytalk_historian")

    def test_connect_rejects_unsupported_factorytalk_family(self):
        ok = self.connector.connect({
            "host": "factorytalk.local",
            "factorytalk_family": "view_se",
            "dry_run": True,
        })
        self.assertFalse(ok)

    def test_test_dry_run_returns_valid_payload(self):
        self.assertTrue(self.connector.connect({"host": "factorytalk.local", "dry_run": True}))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["source"]["vendor"], "rockwell_automation")
        validate_payload(payload)

    def test_read_current_works_via_inherited_pi_web_api_logic(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"WebId": "P0TEST", "Name": "sinusoid", "Path": "\\\\FTHIST01\\sinusoid"}, url="https://factorytalk.local/piwebapi/points"),
            FakeResponse(status_code=200, json_data={
                "WebId": "P0TEST",
                "Name": "sinusoid",
                "Path": "\\\\FTHIST01\\sinusoid",
                "Value": {"Timestamp": "2026-04-20T00:00:00Z", "Value": 55.5, "Good": True, "Questionable": False, "Substituted": False}
            }, url="https://factorytalk.local/piwebapi/streams/P0TEST/value"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"historian_base_url": "https://factorytalk.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "paths": ["\\\\FTHIST01\\sinusoid"]})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["source"]["vendor"], "rockwell_automation")
        self.assertEqual(payload["data"]["records"][0]["value"], 55.5)
        validate_payload(payload)

    def test_discover_notes_are_factorytalk_specific(self):
        items = []
        with patch("connectors.scada.osisoft_pi.connector.OsisoftPiConnector.discover", return_value=[{"type": "notes", "source": {"vendor": "osisoft_aveva"}}]):
            self.assertTrue(self.connector.connect({"host": "factorytalk.local", "dry_run": True}))
            items = self.connector.discover()
        self.assertEqual(items[0]["integration"], "factorytalk_historian_piwebapi")
        self.assertEqual(items[0]["source"]["vendor"], "rockwell_automation")
        self.assertIn("FactoryTalk Historian SE", items[0]["relation"][0])
        self.assertEqual(items[1]["type"], "factorytalk_scope")

    def test_test_dry_run_includes_factorytalk_scope(self):
        self.assertTrue(self.connector.connect({"host": "factorytalk.local", "factorytalk_family": "historian_se", "dry_run": True}))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["scope"]["integration"], "factorytalk_historian_piwebapi")
        self.assertEqual(payload["data"]["records"][0]["factorytalk_family"], "historian_se")
        validate_payload(payload)


if __name__ == "__main__":
    unittest.main()

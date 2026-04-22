import unittest
from unittest.mock import patch

from connectors.scada.osisoft_pi.connector import OsisoftPiConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://pi.local/piwebapi/test", reason="OK"):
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


class TestOsisoftPiConnector(unittest.TestCase):
    def setUp(self):
        self.connector = OsisoftPiConnector()

    def test_connect_dry_run_builds_piwebapi_urls(self):
        ok = self.connector.connect({
            "host": "pi.local",
            "use_tls": True,
            "auth_mode": "basic",
            "username": "demo",
            "password": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["system_url"], "https://pi.local:443/piwebapi/system")
        self.assertEqual(self.connector.client["streams_url"], "https://pi.local:443/piwebapi/streams")
        self.assertEqual(self.connector.client["streamsets_url"], "https://pi.local:443/piwebapi/streamsets")

    def test_connect_live_runs_system_preflight(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"WebExceptionHandler": "ok"}, url="https://pi.local/piwebapi/system")
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            ok = self.connector.connect({
                "base_url": "https://pi.local",
                "auth_mode": "basic",
                "username": "demo",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertEqual(fake_session.auth, ("demo", "secret"))
        self.assertEqual(fake_session.calls[0]["url"], "https://pi.local/piwebapi/system")

    def test_test_dry_run_returns_configured(self):
        self.assertTrue(self.connector.connect({"host": "pi.local", "dry_run": True}))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_current_dry_run_returns_preview(self):
        self.assertTrue(self.connector.connect({"host": "pi.local", "dry_run": True}))
        payload = self.connector.read({
            "operation": "current",
            "paths": ["\\\\PISRV01\\sinusoid"],
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertIn("/streams/{webId}/value", payload["data"]["metadata"]["request"]["url"])
        validate_payload(payload)

    def test_read_current_resolves_point_path_and_normalizes_value(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"WebId": "P0TEST", "Name": "sinusoid", "Path": "\\\\PISRV01\\sinusoid"}, url="https://pi.local/piwebapi/points"),
            FakeResponse(status_code=200, json_data={
                "WebId": "P0TEST",
                "Name": "sinusoid",
                "Path": "\\\\PISRV01\\sinusoid",
                "Value": {"Timestamp": "2026-04-19T22:00:00Z", "Value": 123.4, "Good": True, "Questionable": False, "Substituted": False}
            }, url="https://pi.local/piwebapi/streams/P0TEST/value"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.read({"operation": "current", "paths": ["\\\\PISRV01\\sinusoid"]})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["web_id"], "P0TEST")
        self.assertEqual(record["value"], 123.4)
        self.assertEqual(record["quality"], "good")
        validate_payload(payload)

    def test_read_history_flattens_streamset_payload(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={
                "Items": [
                    {"WebId": "P0A", "Name": "sinusoid_a", "Path": "\\\\PISRV01\\sinusoid_a"},
                    {"WebId": "P0B", "Name": "sinusoid_b", "Path": "\\\\PISRV01\\sinusoid_b"},
                ]
            }, url="https://pi.local/piwebapi/streamsets/recorded"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            with patch.object(self.connector, "_resolve_targets", return_value=(
                [
                    {"web_id": "P0A", "path": "\\\\PISRV01\\sinusoid_a", "target": "\\\\PISRV01\\sinusoid_a", "resource_type": "point"},
                    {"web_id": "P0B", "path": "\\\\PISRV01\\sinusoid_b", "target": "\\\\PISRV01\\sinusoid_b", "resource_type": "point"},
                ],
                []
            )):
                fake_session.responses = [
                    FakeResponse(status_code=200, json_data={
                        "Items": [
                            {
                                "WebId": "P0A",
                                "Name": "sinusoid_a",
                                "Items": [
                                    {"Timestamp": "2026-04-19T00:00:00Z", "Value": 10.0, "Good": True},
                                    {"Timestamp": "2026-04-19T00:01:00Z", "Value": 11.0, "Good": True},
                                ],
                            },
                            {
                                "WebId": "P0B",
                                "Name": "sinusoid_b",
                                "Items": [
                                    {"Timestamp": "2026-04-19T00:00:00Z", "Value": 20.0, "Good": True},
                                ],
                            },
                        ]
                    }, url="https://pi.local/piwebapi/streamsets/recorded")
                ]
                payload = self.connector.read({"operation": "history", "paths": ["a", "b"], "range_hours": 1})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 3)
        self.assertEqual(payload["data"]["records"][0]["timestamp"], "2026-04-19T00:00:00Z")
        validate_payload(payload)

    def test_read_maps_auth_error(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=401, text="unauthorized", headers={"Content-Type": "text/plain"}, reason="Unauthorized")
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            with patch.object(self.connector, "_resolve_targets", return_value=([
                {"web_id": "P0TEST", "path": "\\\\PISRV01\\sinusoid", "target": "\\\\PISRV01\\sinusoid", "resource_type": "point"}
            ], [])):
                payload = self.connector.read({"operation": "current", "paths": ["\\\\PISRV01\\sinusoid"]})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")

    def test_read_returns_partial_when_some_targets_fail_resolution(self):
        self.assertTrue(self.connector.connect({"host": "pi.local", "dry_run": True}))
        self.connector.config["dry_run"] = False
        with patch.object(self.connector, "_resolve_targets", return_value=(
            [{"web_id": "P0TEST", "path": "\\\\PISRV01\\sinusoid", "target": "\\\\PISRV01\\sinusoid", "resource_type": "point"}],
            [{"stage": "resolve", "target": "\\\\PISRV01\\missing", "error": {"code": "read_error", "message": "not found", "details": {}}}]
        )), patch.object(self.connector, "_read_current_targets", return_value=(
            [{"web_id": "P0TEST", "path": "\\\\PISRV01\\sinusoid", "timestamp": "2026-04-19T00:00:00Z", "value": 1.0, "quality": "good"}],
            []
        )):
            payload = self.connector.read({"operation": "current", "paths": ["good", "bad"]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read")
        validate_payload(payload)

    def test_test_live_collects_system_and_server_counts(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"ProductVersion": "2023", "Status": "Healthy"}, url="https://pi.local/piwebapi/system"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "PISRV01"}, {"Name": "PISRV02"}]}, url="https://pi.local/piwebapi/dataservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "AFSRV01"}]}, url="https://pi.local/piwebapi/assetservers"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["dataserver_count"], 2)
        self.assertEqual(payload["data"]["records"][0]["assetserver_count"], 1)
        validate_payload(payload)

    def test_discover_returns_servers_and_search(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "PISRV01", "WebId": "DS1"}]}, url="https://pi.local/piwebapi/dataservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "AFSRV01", "WebId": "AF1"}]}, url="https://pi.local/piwebapi/assetservers"),
            FakeResponse(status_code=200, json_data={"Items": [{"Name": "Pump 01|Speed", "WebId": "A1"}]}, url="https://pi.local/piwebapi/search/query"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True, "discover_query": "Pump"}))
            self.connector.config["dry_run"] = False
            items = self.connector.discover()
        servers = [item for item in items if item.get("type") == "servers"]
        search = [item for item in items if item.get("type") == "search"]
        capabilities = [item for item in items if item.get("type") == "capabilities"]
        self.assertTrue(servers)
        self.assertTrue(search)
        self.assertTrue(capabilities)
        self.assertEqual(servers[0]["metadata"]["dataserver_count"], 1)
        self.assertEqual(search[0]["metadata"]["count"], 1)
        self.assertEqual(capabilities[0]["scope"]["integration"], "pi_web_api")

    def test_read_history_streamset_missing_target_returns_partial(self):
        fake_session = FakeSession(responses=[])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            with patch.object(self.connector, "_resolve_targets", return_value=(
                [
                    {"web_id": "P0A", "path": "\\\\PISRV01\\sinusoid_a", "target": "\\\\PISRV01\\sinusoid_a", "requested_target": "\\\\PISRV01\\sinusoid_a", "resource_type": "point", "resolution_method": "path_lookup"},
                    {"web_id": "P0B", "path": "\\\\PISRV01\\sinusoid_b", "target": "\\\\PISRV01\\sinusoid_b", "requested_target": "\\\\PISRV01\\sinusoid_b", "resource_type": "point", "resolution_method": "path_lookup"},
                ],
                []
            )):
                fake_session.responses = [
                    FakeResponse(status_code=200, json_data={
                        "Items": [
                            {
                                "WebId": "P0A",
                                "Name": "sinusoid_a",
                                "Items": [
                                    {"Timestamp": "2026-04-19T00:00:00Z", "Value": 10.0, "Good": True},
                                ],
                            },
                        ]
                    }, url="https://pi.local/piwebapi/streamsets/recorded")
                ]
                payload = self.connector.read({"operation": "history", "paths": ["a", "b"], "range_hours": 1})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["data"]["metadata"]["failed_targets"], 1)
        self.assertEqual(payload["data"]["records"][0]["resource_type"], "point")
        self.assertEqual(payload["data"]["records"][0]["resolution_method"], "path_lookup")
        validate_payload(payload)

    def test_test_live_includes_endpoint_checks_metadata(self):
        fake_session = FakeSession(responses=[
            FakeResponse(status_code=200, json_data={"ProductVersion": "2023", "Status": "Healthy"}, url="https://pi.local/piwebapi/system"),
            FakeResponse(status_code=200, json_data={"Items": []}, url="https://pi.local/piwebapi/dataservers"),
            FakeResponse(status_code=200, json_data={"Items": []}, url="https://pi.local/piwebapi/assetservers"),
        ])
        with patch("connectors.scada.osisoft_pi.connector.requests.Session", return_value=fake_session):
            self.assertTrue(self.connector.connect({"base_url": "https://pi.local", "dry_run": True}))
            self.connector.config["dry_run"] = False
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["metadata"]["endpoint_checks"]), 3)
        self.assertEqual(payload["data"]["metadata"]["scope"]["integration"], "pi_web_api")
        validate_payload(payload)


if __name__ == "__main__":
    unittest.main()

import base64
import unittest
from unittest.mock import patch

from connectors.iot.azure_iot_hub.connector import AzureIotHubConnector
from core.schema import validate_payload


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None, url="https://my-hub.azure-devices.net/devices/query?api-version=2021-04-12", reason="OK"):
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


class TestAzureIotHubConnector(unittest.TestCase):
    def setUp(self):
        self.connector = AzureIotHubConnector()
        self.shared_access_key = base64.b64encode(b"super-secret-key").decode("ascii")

    def test_connect_with_connection_string(self):
        ok = self.connector.connect({
            "connection_string": f"HostName=my-hub.azure-devices.net;SharedAccessKeyName=iothubowner;SharedAccessKey={self.shared_access_key}",
            "verify_tls": "true",
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["host"], "my-hub.azure-devices.net")
        self.assertEqual(self.connector.auth_mode, "connection_string")

    def test_connect_with_sas_token(self):
        ok = self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "auth_mode": "sas_token",
            "sas_token": "SharedAccessSignature sr=my-hub.azure-devices.net&sig=abc&se=9999999999&skn=iothubowner",
        })
        self.assertTrue(ok)
        self.assertEqual(self.connector._authorization_header(), "SharedAccessSignature sr=my-hub.azure-devices.net&sig=abc&se=9999999999&skn=iothubowner")

    def test_read_dry_run_redacts_headers(self):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
        })
        payload = self.connector.read({
            "mode": "device_twin",
            "device_id": "demo-01",
            "dry_run": True,
            "headers": {"Authorization": "secret"},
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["request"]["headers"]["Authorization"], "***")
        self.assertIn("/twins/demo-01", payload["data"]["metadata"]["request"]["url"])

    def test_twins_query_uses_continuation(self):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
        })
        calls = []
        responses = [
            FakeResponse(json_data=[{"deviceId": "a"}], headers={"Content-Type": "application/json", "x-ms-continuation": "next-1"}),
            FakeResponse(json_data=[{"deviceId": "b"}], headers={"Content-Type": "application/json"}),
        ]

        def fake_request(method, url, headers=None, json=None, timeout=None):
            calls.append({"method": method, "url": url, "headers": headers, "json": json, "timeout": timeout})
            return responses.pop(0)

        self.connector.client["session"].request = fake_request
        payload = self.connector.read({
            "mode": "twins_query",
            "query": "SELECT deviceId FROM devices",
            "page_size": 1,
            "max_pages": 3,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(calls[0]["headers"]["x-ms-max-item-count"], "1")
        self.assertEqual(calls[1]["headers"]["x-ms-continuation"], "next-1")

    def test_device_twin_read(self):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"deviceId": "demo-01", "tags": {"site": "A"}})
        payload = self.connector.read({"mode": "device_twin", "device_id": "demo-01"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["deviceId"], "demo-01")

    def test_test_uses_service_statistics_by_default(self):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"connectedDeviceCount": 7})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["mode"], "service_statistics")
        self.assertEqual(payload["data"]["records"][0]["sample"]["connectedDeviceCount"], 7)

    def test_discover_returns_capabilities_and_stats(self):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
            "profiles": {"inventory": {"mode": "twins_query", "query": "SELECT * FROM devices"}},
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(json_data={"connectedDeviceCount": 3})
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "capabilities")
        self.assertEqual(items[2]["type"], "service_statistics")
        self.assertEqual(items[2]["records"][0]["connectedDeviceCount"], 3)

    def test_http_429_maps_to_rate_limit(self):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
        })
        self.connector.client["session"].request = lambda *args, **kwargs: FakeResponse(
            status_code=429,
            json_data={"message": "slow down"},
            headers={"Content-Type": "application/json", "Retry-After": "7"},
            reason="Too Many Requests",
        )
        payload = self.connector.read({"mode": "service_statistics"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "rate_limit")
        self.assertEqual(payload["error"]["details"]["retry_after"], "7")

    @patch("time.time", return_value=1700000000)
    def test_generates_cached_sas_token_from_shared_access_key(self, _mock_time):
        self.connector.connect({
            "host": "my-hub.azure-devices.net",
            "shared_access_key_name": "iothubowner",
            "shared_access_key": self.shared_access_key,
            "token_ttl_seconds": 3600,
        })
        token1 = self.connector._authorization_header()
        token2 = self.connector._authorization_header()
        self.assertTrue(token1.startswith("SharedAccessSignature sr=my-hub.azure-devices.net"))
        self.assertEqual(token1, token2)


if __name__ == "__main__":
    unittest.main()

import types
import unittest
from unittest.mock import patch

from connectors.databases.influxdb.connector import InfluxdbConnector
from core.schema import validate_payload


class FakeRecord:
    def __init__(self, values):
        self.values = values


class FakeTable:
    def __init__(self, records):
        self.records = records


class FakeBucket:
    def __init__(self, name, bucket_id=None, org_id=None, retention_rules=None):
        self.name = name
        self.id = bucket_id or f"id-{name}"
        self.org_id = org_id or "org-1"
        self.retention_rules = retention_rules or []


class FakeBucketList:
    def __init__(self, buckets):
        self.buckets = buckets


class FakeBucketsApi:
    def __init__(self, buckets):
        self._buckets = buckets

    def find_buckets(self):
        return FakeBucketList(self._buckets)


class FakeQueryApi:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []

    def query(self, org=None, query=None):
        self.calls.append({"org": org, "query": query})
        if self.responses:
            result = self.responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return []


class FakeHealth:
    def __init__(self, status="pass", message="ready", name="influxdb", version="2.7"):
        self.status = status
        self.message = message
        self.name = name
        self.version = version


class FakeInfluxDBClient:
    def __init__(self, *, ping_result=True, health=None, buckets=None, query_responses=None, **kwargs):
        self.kwargs = kwargs
        self._ping_result = ping_result
        self._health = health or FakeHealth()
        self._buckets = buckets or []
        self._query_api = FakeQueryApi(query_responses)

    def ping(self):
        return self._ping_result

    def health(self):
        return self._health

    def buckets_api(self):
        return FakeBucketsApi(self._buckets)

    def query_api(self):
        return self._query_api


class FakeDriverModule:
    def __init__(self, client_factory):
        self._client_factory = client_factory
        self.calls = []

    def InfluxDBClient(self, **kwargs):
        self.calls.append(kwargs)
        return self._client_factory(**kwargs)


class TestInfluxDBConnector(unittest.TestCase):
    def setUp(self):
        self.connector = InfluxdbConnector()

    def _config(self, **extra):
        config = {
            "url": "https://influxdb.example.com",
            "org": "acme-industrial",
            "token": "secret-token",
            "bucket": "plant_telemetry",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "influxdb")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_builds_url_from_host(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            ok = self.connector.connect({
                "host": "influxdb.internal:8086",
                "use_tls": False,
                "org": "acme",
                "token": "secret",
                "dry_run": True,
            })
        self.assertTrue(ok)
        self.assertEqual(self.connector._last_source["host"], "http://influxdb.internal:8086")

    def test_connect_uses_official_driver_and_ping(self):
        fake_driver = FakeDriverModule(lambda **kwargs: FakeInfluxDBClient(**kwargs))
        with patch("importlib.import_module", return_value=fake_driver):
            ok = self.connector.connect(self._config(timeout=25, verify_ssl=False))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "influxdb-client")
        self.assertEqual(fake_driver.calls[0]["url"], "https://influxdb.example.com")
        self.assertEqual(fake_driver.calls[0]["org"], "acme-industrial")
        self.assertEqual(fake_driver.calls[0]["timeout"], 25)
        self.assertFalse(fake_driver.calls[0]["verify_ssl"])

    def test_connect_rejects_missing_org(self):
        ok = self.connector.connect({"url": "https://influxdb.example.com", "token": "secret"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_half_client_cert_pair(self):
        self.assertFalse(self.connector.connect(self._config(cert_file="/tmp/client.crt", dry_run=True)))
        self.assertFalse(self.connector.connect(self._config(cert_key_file="/tmp/client.key", dry_run=True)))

    def test_read_dry_run_structured_query(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "measurement": "line_metrics",
            "fields": ["temperature", "pressure"],
            "tags": {"line": "L1"},
            "start": "-6h",
            "aggregate_window": "5m",
            "aggregate_fn": "mean",
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["flux_preview"]
        self.assertIn('from(bucket: "plant_telemetry")', preview)
        self.assertIn('r._measurement == "line_metrics"', preview)
        self.assertIn('aggregateWindow(every: 5m, fn: mean', preview)

    def test_read_rejects_side_effect_flux(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"flux": 'from(bucket: "x") |> range(start: -1h) |> to(bucket: "other")', "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_invalid_aggregate(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "measurement": "line_metrics",
            "aggregate_window": "5m",
            "aggregate_fn": "evil",
        })
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"flux": 'from(bucket: "plant_telemetry") |> range(start: -1h)'})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")

    def test_read_executes_query_and_flattens_records(self):
        client = FakeInfluxDBClient(
            query_responses=[[
                FakeTable([
                    FakeRecord({"_time": "2026-04-20T00:00:00Z", "_measurement": "line_metrics", "temperature": 22.4, "pressure": 1.2}),
                    FakeRecord({"_time": "2026-04-20T00:05:00Z", "_measurement": "line_metrics", "temperature": 22.8, "pressure": 1.1}),
                ])
            ]]
        )
        self.connector.client = client
        self.connector.connected = True
        self.connector._connect_config = self._config()
        self.connector.source(host="https://influxdb.example.com", source_type="database", vendor="influxdb")

        payload = self.connector.read({
            "measurement": "line_metrics",
            "fields": ["temperature", "pressure"],
            "tags": {"line": "L1"},
            "start": "-1h",
            "limit": 2,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(payload["data"]["records"][0]["temperature"], 22.4)
        self.assertEqual(client.query_api().calls[0]["org"], "acme-industrial")

    def test_test_returns_health_and_bucket_visibility(self):
        client = FakeInfluxDBClient(buckets=[FakeBucket("plant_telemetry"), FakeBucket("archive")])
        self.connector.client = client
        self.connector.connected = True
        self.connector._connect_config = self._config()
        self.connector.source(host="https://influxdb.example.com", source_type="database", vendor="influxdb")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        record = payload["data"]["records"][0]
        self.assertTrue(record["ping"])
        self.assertTrue(record["configured_bucket_visible"])
        self.assertEqual(record["bucket_count"], 2)
        self.assertEqual(record["health"]["status"], "pass")

    def test_discover_returns_hint_when_not_connected(self):
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "schema_discovery")

    def test_discover_uses_schema_flux_helpers(self):
        client = FakeInfluxDBClient(
            buckets=[FakeBucket("plant_telemetry")],
            query_responses=[
                [FakeTable([FakeRecord({"_value": "line_metrics"}), FakeRecord({"_value": "energy"})])],
                [FakeTable([FakeRecord({"_value": "temperature"}), FakeRecord({"_value": "pressure"})])],
                [FakeTable([FakeRecord({"_value": "line"}), FakeRecord({"_value": "asset"})])],
                [FakeTable([FakeRecord({"_value": "kwh"})])],
                [FakeTable([FakeRecord({"_value": "line"})])],
            ],
        )
        self.connector.client = client
        self.connector.connected = True
        self.connector._connect_config = self._config(discover_limit=10)

        items = self.connector.discover()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["bucket"], "plant_telemetry")
        self.assertEqual(items[0]["bucket_id"], "id-plant_telemetry")
        self.assertEqual(items[0]["org_id"], "org-1")
        self.assertTrue(items[0]["bucket_visible"])
        self.assertEqual(items[0]["measurements"][0]["measurement"], "line_metrics")
        self.assertEqual(items[0]["measurements"][0]["field_keys"], ["temperature", "pressure"])
        self.assertEqual(items[0]["measurements"][0]["tag_keys"], ["line", "asset"])
        queries = [call["query"] for call in client.query_api().calls]
        self.assertTrue(any("schema.measurements" in q for q in queries))
        self.assertTrue(any("schema.measurementFieldKeys" in q for q in queries))
        self.assertTrue(any("schema.measurementTagKeys" in q for q in queries))


if __name__ == "__main__":
    unittest.main()

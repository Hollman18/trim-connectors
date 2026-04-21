import types
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from connectors.scada.aveva_historian.connector import AvevaHistorianConnector
from core.schema import validate_payload


class FakeCursor:
    def __init__(self, execute_results=None):
        self.execute_calls = []
        self._execute_results = list(execute_results or [])
        self.description = []
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.execute_calls.append((sql, params))
        if not self._execute_results:
            self.description = []
            self._rows = []
            return
        result = self._execute_results.pop(0)
        if isinstance(result, Exception):
            raise result
        self.description = result.get("description", [])
        self._rows = result.get("rows", [])

    def fetchall(self):
        return list(self._rows)


class FakeConnection:
    def __init__(self, cursor_factory):
        self.cursor_factory = cursor_factory
        self.timeout = None
        self.closed = False

    def cursor(self):
        return self.cursor_factory()

    def close(self):
        self.closed = True


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection


class TestAvevaHistorianConnector(unittest.TestCase):
    def setUp(self):
        self.connector = AvevaHistorianConnector()

    def _config(self, **extra):
        cfg = {
            "host": "historian-sql.local",
            "database": "Runtime",
            "user": "trim_reader",
            "password": "secret",
        }
        cfg.update(extra)
        return cfg

    def test_connect_dry_run_uses_runtime_defaults(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._config["tag_table"], "dbo.Tag")
        self.assertEqual(self.connector._config["current_source"], "dbo.Live")
        self.assertEqual(self.connector._config["history_source"], "dbo.History")

    def test_connect_builds_sql_server_connection_string(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)
        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(query_timeout=45))
        self.assertTrue(ok)
        kwargs = driver.calls[0]
        self.assertIn("DRIVER={ODBC Driver 18 for SQL Server}", kwargs["connection_string"])
        self.assertIn("SERVER=historian-sql.local,1433", kwargs["connection_string"])
        self.assertIn("DATABASE=Runtime", kwargs["connection_string"])
        self.assertIn("UID=trim_reader", kwargs["connection_string"])
        self.assertIn("PWD=secret", kwargs["connection_string"])
        self.assertEqual(connection.timeout, 45)

    def test_test_dry_run_payload(self):
        self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)

    def test_read_current_ok(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("TagName",), ("DateTime",), ("Value",), ("QualityDetail",)],
            "rows": [("Boiler01.Pressure", datetime(2026, 4, 20, 12, 0, tzinfo=timezone.utc), 7.5, "Good")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._config = self.connector._normalize_config(self._config())
        self.connector.source(host="historian-sql.local", source_type="scada", vendor="aveva")

        payload = self.connector.read({"operation": "current", "tag": "Boiler01.Pressure"})
        self.assertEqual(payload["status"], "ok")
        record = payload["data"]["records"][0]
        self.assertEqual(record["tag_name"], "Boiler01.Pressure")
        self.assertEqual(record["value"], 7.5)
        self.assertEqual(record["quality"], "Good")
        validate_payload(payload)

    def test_read_history_ok(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("TagName",), ("DateTime",), ("Value",), ("QualityDetail",)],
            "rows": [
                ("Boiler01.Pressure", datetime(2026, 4, 20, 12, 0, tzinfo=timezone.utc), 7.5, "Good"),
                ("Boiler01.Pressure", datetime(2026, 4, 20, 12, 1, tzinfo=timezone.utc), 7.7, "Good"),
            ],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._config = self.connector._normalize_config(self._config())
        self.connector.source(host="historian-sql.local", source_type="scada", vendor="aveva")

        payload = self.connector.read({
            "operation": "history",
            "tag": "Boiler01.Pressure",
            "start_time": "2026-04-20T12:00:00Z",
            "end_time": "2026-04-20T12:05:00Z",
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 2)
        validate_payload(payload)

    def test_read_partial_when_one_tag_fails(self):
        cursor = FakeCursor(execute_results=[
            {
                "description": [("TagName",), ("DateTime",), ("Value",), ("QualityDetail",)],
                "rows": [("good.tag", datetime(2026, 4, 20, 12, 0, tzinfo=timezone.utc), 1.0, "Good")],
            },
            RuntimeError("timeout on second tag"),
        ])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._config = self.connector._normalize_config(self._config())
        self.connector.source(host="historian-sql.local", source_type="scada", vendor="aveva")

        payload = self.connector.read({"operation": "current", "tags": ["good.tag", "bad.tag"]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "partial_read")
        validate_payload(payload)

    def test_read_sql_dry_run_rejects_mutation(self):
        self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        payload = self.connector.read({"operation": "sql", "sql": "DELETE FROM dbo.History", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_discover_returns_tag_preview(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("tag_name",), ("description",), ("eng_units",), ("retrieval_enabled",), ("min_eu",), ("max_eu",)],
            "rows": [
                ("Boiler01.Pressure", "Boiler pressure", "bar", True, 0, 20),
                ("Boiler01.Temp", "Boiler temp", "C", True, 0, 400),
            ],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._config = self.connector._normalize_config(self._config())
        self.connector.source(host="historian-sql.local", source_type="scada", vendor="aveva")

        items = self.connector.discover()
        tag_items = [item for item in items if item.get("type") == "tags"]
        self.assertEqual(len(tag_items), 1)
        self.assertEqual(tag_items[0]["metadata"]["count"], 2)


if __name__ == "__main__":
    unittest.main()

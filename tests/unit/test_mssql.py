import types
import unittest
from unittest.mock import patch

from connectors.databases.mssql.connector import MssqlConnector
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
        if self._execute_results:
            result = self._execute_results.pop(0)
            if isinstance(result, Exception):
                raise result
            self.description = result.get("description", [])
            self._rows = result.get("rows", [])
        else:
            self.description = []
            self._rows = []

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class FakeConnection:
    def __init__(self, cursor_factory):
        self.cursor_factory = cursor_factory
        self.timeout = None

    def cursor(self):
        return self.cursor_factory()


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection


class TestMssqlConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MssqlConnector()

    def _config(self, **extra):
        config = {
            "host": "sql.internal",
            "port": 1433,
            "database": "plant",
            "user": "trim_reader",
            "password": "secret",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "sql_server")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_uses_pyodbc_with_expected_connection_string(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(query_timeout=45, application_name="trim sql"))

        self.assertTrue(ok)
        self.assertEqual(self.connector._driver_name, "pyodbc")
        kwargs = driver.calls[0]
        self.assertIn("DRIVER={ODBC Driver 18 for SQL Server}", kwargs["connection_string"])
        self.assertIn("SERVER=sql.internal,1433", kwargs["connection_string"])
        self.assertIn("DATABASE=plant", kwargs["connection_string"])
        self.assertIn("UID=trim_reader", kwargs["connection_string"])
        self.assertIn("PWD=secret", kwargs["connection_string"])
        self.assertEqual(kwargs["autocommit"], False)
        self.assertEqual(connection.timeout, 45)

    def test_connect_supports_dsn_without_import_in_dry_run(self):
        self.assertTrue(self.connector.connect({"dsn": "TrimProd", "dry_run": True}))
        self.assertEqual(self.connector._last_source["host"], "dsn:TrimProd")

    def test_connect_supports_access_token(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({
                "host": "azure.database.windows.net",
                "database": "plant",
                "access_token": "abc123",
            })

        self.assertTrue(ok)
        attrs_before = driver.calls[0]["attrs_before"]
        self.assertIn(self.connector.ACCESS_TOKEN_ATTR, attrs_before)
        self.assertIsInstance(attrs_before[self.connector.ACCESS_TOKEN_ATTR], bytes)
        self.assertNotIn("UID=", driver.calls[0]["connection_string"])
        self.assertNotIn("PWD=", driver.calls[0]["connection_string"])

    def test_connect_rejects_trust_server_certificate_without_encrypt(self):
        ok = self.connector.connect(self._config(encrypt=False, trust_server_certificate=True))
        self.assertFalse(ok)

    def test_connect_rejects_trusted_connection_with_user(self):
        ok = self.connector.connect(self._config(trusted_connection=True))
        self.assertFalse(ok)

    def test_read_rejects_mutating_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "DELETE FROM dbo.assets", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_multi_statement_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1; SELECT 2", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_admin_pattern(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT * FROM OPENROWSET('SQLNCLI', 'x', 'SELECT 1')", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_named_params(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1", "named_params": {"id": 1}, "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_structured_select(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "schema": "dbo",
            "table": "assets",
            "columns": ["asset_id", "status"],
            "where": {"line_id": "LINE-01"},
            "order_by": [{"column": "asset_id", "direction": "DESC"}],
            "limit": 50,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn("SELECT TOP 50", preview)
        self.assertIn("FROM [dbo].[assets]", preview)
        self.assertIn("ORDER BY [asset_id] DESC", preview)

    def test_read_structured_select_renders_is_null(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "table": "assets",
            "where": {"retired_at": None},
        })
        self.assertEqual(payload["status"], "ok")
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn("[retired_at] IS NULL", preview)

    def test_read_executes_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("asset_id",), ("status",)],
            "rows": [("A-1", "running"), ("A-2", "idle")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="sql.internal", source_type="database", vendor="sql_server")

        payload = self.connector.read({
            "sql": "SELECT asset_id, status FROM dbo.assets WHERE line_id = ?",
            "params": ["LINE-01"],
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(cursor.execute_calls[0][1], ["LINE-01"])

    def test_test_runs_health_query(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("database_name",), ("login_name",), ("server_name",), ("server_version",)],
            "rows": [("plant", "trim_reader", "sql01", "Microsoft SQL Server 2022")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="sql.internal", source_type="database", vendor="sql_server")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["database_name"], "plant")
        validate_payload(payload)

    def test_discover_groups_columns(self):
        cursor = FakeCursor(execute_results=[{
            "rows": [
                ("plant", "dbo", "assets", "BASE TABLE", "asset_id", "nvarchar", 1, "NO"),
                ("plant", "dbo", "assets", "BASE TABLE", "status", "nvarchar", 2, "YES"),
                ("plant", "dbo", "events_view", "VIEW", "event_id", "uniqueidentifier", 1, "NO"),
            ]
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"discover_limit": 100}
        self.connector.source(host="sql.internal", source_type="database", vendor="sql_server")

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["database"], "plant")
        self.assertEqual(items[0]["columns"][0]["name"], "asset_id")


if __name__ == "__main__":
    unittest.main()

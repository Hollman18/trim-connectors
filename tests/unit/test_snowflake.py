import types
import unittest
from unittest.mock import patch

from connectors.databases.snowflake.connector import SnowflakeConnector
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

    def cursor(self):
        return self.cursor_factory()


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection


class TestSnowflakeConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SnowflakeConnector()

    def _config(self, **extra):
        config = {
            "account": "myorg-myaccount",
            "user": "trim_reader",
            "password": "secret",
            "warehouse": "COMPUTE_WH",
            "database": "ANALYTICS",
            "schema": "PUBLIC",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "snowflake")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_uses_official_driver(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config())

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "snowflake-connector-python")
        kwargs = driver.calls[0]
        self.assertEqual(kwargs["account"], "myorg-myaccount")
        self.assertEqual(kwargs["warehouse"], "COMPUTE_WH")
        self.assertEqual(kwargs["paramstyle"], "pyformat")
        self.assertEqual(kwargs["session_parameters"]["QUERY_TAG"], "trim-snowflake-connector")

    def test_connect_rejects_missing_account_or_host(self):
        ok = self.connector.connect({"user": "trim_reader", "password": "secret"})
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_private_key_and_password_together(self):
        ok = self.connector.connect(self._config(private_key_file="/tmp/key.p8"))
        self.assertFalse(ok)

    def test_connect_rejects_oauth_without_token(self):
        ok = self.connector.connect(self._config(authenticator="oauth", password=None))
        self.assertFalse(ok)

    def test_read_rejects_mutating_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "DELETE FROM ANALYTICS.PUBLIC.ASSETS", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_multi_statement_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1; SELECT 2", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_comments(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1 -- comment", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_system_function_pattern(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT SYSTEM$WAIT(5)", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_structured_select(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "database": "ANALYTICS",
            "schema": "PUBLIC",
            "table": "ASSETS",
            "columns": ["ASSET_ID", "STATUS"],
            "where": {"LINE_ID": "LINE-01"},
            "order_by": [{"column": "ASSET_ID", "direction": "DESC"}],
            "limit": 50,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn('FROM "ANALYTICS"."PUBLIC"."ASSETS"', preview)
        self.assertIn('ORDER BY "ASSET_ID" DESC', preview)

    def test_read_executes_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("ASSET_ID",), ("STATUS",)],
            "rows": [("A-1", "running"), ("A-2", "idle")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="myorg-myaccount.snowflakecomputing.com", source_type="database", vendor="snowflake")

        payload = self.connector.read({
            "sql": "SELECT ASSET_ID, STATUS FROM ANALYTICS.PUBLIC.ASSETS WHERE LINE_ID = %s LIMIT %s",
            "params": ["LINE-01", 2],
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(cursor.execute_calls[0][1], ["LINE-01", 2])

    def test_read_executes_named_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("ASSET_ID",), ("STATUS",)],
            "rows": [("A-1", "running")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="myorg-myaccount.snowflakecomputing.com", source_type="database", vendor="snowflake")

        payload = self.connector.read({
            "sql": "SELECT ASSET_ID, STATUS FROM ANALYTICS.PUBLIC.ASSETS WHERE ASSET_ID = %(asset_id)s",
            "named_params": {"asset_id": "A-1"},
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(cursor.execute_calls[0][1], {"asset_id": "A-1"})

    def test_test_runs_health_query(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("account",), ("current_user",), ("current_role",), ("current_warehouse",), ("current_database",), ("current_schema",)],
            "rows": [("MYORG-MYACCOUNT", "TRIM_READER", "TRIM_READER", "COMPUTE_WH", "ANALYTICS", "PUBLIC")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="myorg-myaccount.snowflakecomputing.com", source_type="database", vendor="snowflake")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["account"], "MYORG-MYACCOUNT")
        validate_payload(payload)

    def test_discover_groups_columns_for_scoped_database(self):
        cursor = FakeCursor(execute_results=[{
            "rows": [
                ("ANALYTICS", "PUBLIC", "ASSETS", "BASE TABLE", "ASSET_ID", "TEXT", 1, "NO"),
                ("ANALYTICS", "PUBLIC", "ASSETS", "BASE TABLE", "STATUS", "TEXT", 2, "YES"),
                ("ANALYTICS", "PUBLIC", "ASSET_EVENTS", "VIEW", "EVENT_ID", "TEXT", 1, "NO"),
            ]
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"database": "ANALYTICS", "discover_limit": 100}

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["database"], "ANALYTICS")
        self.assertEqual(items[0]["columns"][0]["name"], "ASSET_ID")

    def test_discover_returns_hint_without_database_scope(self):
        self.connector.client = FakeConnection(lambda: FakeCursor())
        self.connector.connected = True
        self.connector._connect_config = {"discover_limit": 100}

        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "catalog_discovery")
        self.assertIn("database or discover_databases", items[0]["hint"])


if __name__ == "__main__":
    unittest.main()

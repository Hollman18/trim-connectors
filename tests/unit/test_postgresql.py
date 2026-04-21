import types
import unittest
from unittest.mock import patch

from connectors.databases.postgresql.connector import PostgreSQLConnector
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
        self.autocommit = False
        self.prepare_threshold = "unset"

    def cursor(self):
        return self.cursor_factory()


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection


class TestPostgreSQLConnector(unittest.TestCase):
    def setUp(self):
        self.connector = PostgreSQLConnector()

    def _config(self, **extra):
        config = {
            "host": "db.internal",
            "port": 5432,
            "dbname": "plant",
            "user": "trim_reader",
            "password": "secret",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "postgresql")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_uses_psycopg_when_available(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", side_effect=lambda name: fake_module if name == "psycopg" else (_ for _ in ()).throw(ModuleNotFoundError(name))):
            ok = self.connector.connect(self._config(statement_timeout_ms=15000, prepare_threshold=None))

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "psycopg")
        self.assertTrue(driver.calls)
        self.assertEqual(connection.autocommit, True)
        self.assertIsNone(connection.prepare_threshold)
        kwargs = driver.calls[0]
        self.assertEqual(kwargs["host"], "db.internal")
        self.assertIn("statement_timeout=15000", kwargs["options"])
        self.assertIn("default_transaction_read_only=on", kwargs["options"])

    def test_connect_falls_back_to_psycopg2(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        psycopg2_module = types.SimpleNamespace(connect=driver.connect)

        def fake_import(name):
            if name == "psycopg":
                raise ModuleNotFoundError(name)
            if name == "psycopg2":
                return psycopg2_module
            raise ModuleNotFoundError(name)

        with patch("importlib.import_module", side_effect=fake_import):
            ok = self.connector.connect(self._config())

        self.assertTrue(ok)
        self.assertEqual(self.connector._driver_name, "psycopg2")

    def test_connect_rejects_invalid_ssl_mode_requirements(self):
        ok = self.connector.connect(self._config(sslmode="verify-full"))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_incomplete_client_certificate_pair(self):
        self.assertFalse(self.connector.connect(self._config(sslcert="/tmp/client.crt")))
        self.assertFalse(self.connector.connect(self._config(sslkey="/tmp/client.key")))

    def test_connect_rejects_unsafe_search_path(self):
        ok = self.connector.connect(self._config(search_path="public;DROP SCHEMA public"))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_rejects_mutating_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "DELETE FROM public.assets", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_multi_statement_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1; SELECT 2", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_dangerous_server_file_function(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT pg_read_file('/etc/passwd')", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_sql_comments_in_raw_mode(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1 -- comment", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_select_into(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT * INTO tmp_assets FROM public.assets", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_locking_clause(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT * FROM public.assets FOR UPDATE", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_pg_sleep(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT pg_sleep(5)", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_invalid_params_type(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1", "params": "not-a-sequence", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_invalid_named_params_type(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT %(asset_id)s", "named_params": ["A-1"], "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_structured_select(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "schema": "public",
            "table": "assets",
            "columns": ["asset_id", "status"],
            "where": {"line_id": "LINE-01"},
            "order_by": [{"column": "asset_id", "direction": "DESC"}],
            "limit": 50,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn('FROM "public"."assets"', preview)
        self.assertIn('ORDER BY "asset_id" DESC', preview)

    def test_read_structured_select_renders_is_null(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "schema": "public",
            "table": "assets",
            "where": {"retired_at": None},
        })
        self.assertEqual(payload["status"], "ok")
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn('"retired_at" IS NULL', preview)

    def test_read_executes_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("asset_id",), ("status",)],
            "rows": [("A-1", "running"), ("A-2", "idle")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="db.internal", source_type="database", vendor="postgresql")

        payload = self.connector.read({
            "sql": "SELECT asset_id, status FROM public.assets WHERE line_id = %s LIMIT %s",
            "params": ["LINE-01", 2],
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(cursor.execute_calls[0][1], ["LINE-01", 2])

    def test_read_executes_named_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("asset_id",), ("status",)],
            "rows": [("A-1", "running")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="db.internal", source_type="database", vendor="postgresql")

        payload = self.connector.read({
            "sql": "SELECT asset_id, status FROM public.assets WHERE asset_id = %(asset_id)s",
            "named_params": {"asset_id": "A-1"},
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 1)
        self.assertEqual(cursor.execute_calls[0][1], {"asset_id": "A-1"})

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"sql": "SELECT 1"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")

    def test_test_runs_health_query(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("db",), ("current_user",), ("server_version",), ("ok",)],
            "rows": [("plant", "trim_reader", "PostgreSQL 16", 1)],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="db.internal", source_type="database", vendor="postgresql")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["db"], "plant")
        validate_payload(payload)

    def test_discover_groups_columns(self):
        cursor = FakeCursor(execute_results=[{
            "rows": [
                ("public", "assets", "BASE TABLE", "asset_id", "text", 1, "NO"),
                ("public", "assets", "BASE TABLE", "status", "text", 2, "YES"),
                ("public", "events", "VIEW", "event_id", "uuid", 1, "NO"),
            ]
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"discover_limit": 100}

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["schema"], "public")
        self.assertEqual(items[0]["columns"][0]["name"], "asset_id")

    def test_connect_uses_dsn_for_psycopg_and_redacts_source_host(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({
                "dsn": "postgresql://trim_reader:secret@db.internal:5432/plant",
                "sslmode": "prefer",
            })

        self.assertTrue(ok)
        self.assertEqual(self.connector._last_source["host"], "dsn:redacted")
        self.assertEqual(driver.calls[0]["conninfo"], "postgresql://trim_reader:secret@db.internal:5432/plant")


if __name__ == "__main__":
    unittest.main()

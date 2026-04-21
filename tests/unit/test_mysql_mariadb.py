import types
import unittest
from unittest.mock import patch

from connectors.databases.mysql_mariadb.connector import MysqlMariadbConnector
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
        self.autocommit_calls = []

    def cursor(self):
        return self.cursor_factory()

    def autocommit(self, value):
        self.autocommit_calls.append(value)


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection


class TestMysqlMariadbConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MysqlMariadbConnector()

    def _config(self, **extra):
        config = {
            "host": "db.internal",
            "port": 3306,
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
        self.assertEqual(self.connector._last_source["vendor"], "mysql_mariadb")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_uses_pymysql_and_applies_tls_kwargs(self):
        setup_cursor = FakeCursor()
        connection = FakeConnection(lambda: setup_cursor)
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(
                username="trim_reader",
                ssl_verify_cert=True,
                ssl_verify_identity=True,
                ssl_ca="/etc/ssl/certs/mysql-ca.pem",
                ssl_cert="/etc/ssl/certs/client.crt",
                ssl_key="/etc/ssl/private/client.key",
                tls_versions=["TLSv1.2", "TLSv1.3"],
                server_public_key="/etc/mysql/server.pub",
                autocommit=False,
            ))

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "pymysql")
        kwargs = driver.calls[0]
        self.assertEqual(kwargs["host"], "db.internal")
        self.assertEqual(kwargs["database"], "plant")
        self.assertEqual(kwargs["user"], "trim_reader")
        self.assertEqual(kwargs["ssl"]["ca"], "/etc/ssl/certs/mysql-ca.pem")
        self.assertEqual(kwargs["ssl"]["cert"], "/etc/ssl/certs/client.crt")
        self.assertEqual(kwargs["ssl"]["key"], "/etc/ssl/private/client.key")
        self.assertEqual(kwargs["ssl"]["tls_versions"], ["TLSv1.2", "TLSv1.3"])
        self.assertTrue(kwargs["ssl_verify_cert"])
        self.assertTrue(kwargs["ssl_verify_identity"])
        self.assertEqual(kwargs["server_public_key"], "/etc/mysql/server.pub")
        self.assertEqual(connection.autocommit_calls[0], False)
        self.assertEqual(setup_cursor.execute_calls[0][0], "SET SESSION TRANSACTION READ ONLY")

    def test_connect_rejects_invalid_tls_combination(self):
        ok = self.connector.connect(self._config(ssl_verify_identity=True))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_incomplete_client_certificate_pair(self):
        self.assertFalse(self.connector.connect(self._config(ssl_cert="/tmp/client.crt")))
        self.assertFalse(self.connector.connect(self._config(ssl_key="/tmp/client.key")))

    def test_connect_rejects_custom_init_command(self):
        ok = self.connector.connect(self._config(init_command="SET sql_mode='ANSI'"))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_bad_tls_version(self):
        ok = self.connector.connect(self._config(tls_versions=["SSLv3"]))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_rejects_mutating_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "DELETE FROM assets", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_multi_statement_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1; SELECT 2", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_sql_comments(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1 -- comment", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_load_file(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT LOAD_FILE('/etc/passwd')", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_for_update(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT * FROM assets FOR UPDATE", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_bad_named_params(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT %(asset_id)s", "named_params": ["A-1"], "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_structured_select(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "schema": "plant",
            "table": "assets",
            "columns": ["asset_id", "status"],
            "where": {"line_id": "LINE-01"},
            "order_by": [{"column": "asset_id", "direction": "DESC"}],
            "limit": 50,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn("FROM `plant`.`assets`", preview)
        self.assertIn("ORDER BY `asset_id` DESC", preview)

    def test_read_executes_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("asset_id",), ("status",)],
            "rows": [("A-1", "running"), ("A-2", "idle")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="db.internal", source_type="database", vendor="mysql_mariadb")

        payload = self.connector.read({
            "sql": "SELECT asset_id, status FROM assets WHERE line_id = %s LIMIT %s",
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
        self.connector.source(host="db.internal", source_type="database", vendor="mysql_mariadb")

        payload = self.connector.read({
            "sql": "SELECT asset_id, status FROM assets WHERE asset_id = %(asset_id)s",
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
            "description": [("db",), ("current_user",), ("server_version",), ("version_comment",), ("ok",)],
            "rows": [("plant", "trim_reader@%", "8.0.36", "MySQL Community Server - GPL", 1)],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="db.internal", source_type="database", vendor="mysql_mariadb")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["db"], "plant")
        validate_payload(payload)

    def test_discover_groups_columns(self):
        cursor = FakeCursor(execute_results=[{
            "rows": [
                ("plant", "assets", "BASE TABLE", "asset_id", "varchar", 1, "NO"),
                ("plant", "assets", "BASE TABLE", "status", "varchar", 2, "YES"),
                ("plant", "active_assets", "VIEW", "asset_id", "varchar", 1, "NO"),
            ]
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"discover_limit": 100, "exclude_schemas": ["mysql", "sys"]}

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["schema"], "plant")
        self.assertEqual(items[0]["columns"][0]["name"], "asset_id")
        self.assertEqual(cursor.execute_calls[0][1], ["mysql", "sys", 100])


if __name__ == "__main__":
    unittest.main()

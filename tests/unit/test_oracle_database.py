import types
import unittest
from unittest.mock import patch

from connectors.databases.oracle_database.connector import OracleDatabaseConnector
from core.schema import validate_payload


class FakeCursor:
    def __init__(self, execute_results=None):
        self.execute_calls = []
        self._execute_results = list(execute_results or [])
        self.description = []
        self._rows = []
        self.arraysize = None
        self.prefetchrows = None
        self.outputtypehandler = None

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
        self.stmtcachesize = 0

    def cursor(self):
        return self.cursor_factory()


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []
        self.init_calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection

    def init_oracle_client(self, **kwargs):
        self.init_calls.append(kwargs)


class TestOracleDatabaseConnector(unittest.TestCase):
    def setUp(self):
        OracleDatabaseConnector._THICK_MODE_INITIALIZED = False
        self.connector = OracleDatabaseConnector()

    def _config(self, **extra):
        config = {
            "host": "oracle-db.internal",
            "port": 1521,
            "service_name": "XEPDB1",
            "username": "trim_reader",
            "password": "secret",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "oracle")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_uses_oracledb_driver(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect, init_oracle_client=driver.init_oracle_client)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(stmtcachesize=42))

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "oracledb")
        self.assertEqual(connection.stmtcachesize, 42)
        kwargs = driver.calls[0]
        self.assertEqual(kwargs["user"], "trim_reader")
        self.assertIn("SERVICE_NAME=XEPDB1", kwargs["dsn"])
        self.assertIn("PROTOCOL=TCP", kwargs["dsn"])

    def test_connect_supports_optional_thick_mode_init(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect, init_oracle_client=driver.init_oracle_client)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(thick_mode=True, thin_mode=False, thick_lib_dir="/opt/oracle/instantclient", config_dir="/etc/tns"))

        self.assertTrue(ok)
        self.assertEqual(driver.init_calls[0]["lib_dir"], "/opt/oracle/instantclient")
        self.assertEqual(driver.init_calls[0]["config_dir"], "/etc/tns")

    def test_connect_rejects_missing_service_or_sid(self):
        ok = self.connector.connect({"host": "oracle-db.internal", "username": "trim_reader", "password": "secret"})
        self.assertFalse(ok)

    def test_connect_rejects_both_service_and_sid(self):
        ok = self.connector.connect(self._config(sid="XE"))
        self.assertFalse(ok)

    def test_connect_rejects_wallet_password_without_wallet_location(self):
        ok = self.connector.connect(self._config(protocol="tcps", wallet_password="secret"))
        self.assertFalse(ok)

    def test_connect_rejects_ssl_server_cert_dn_without_tcps(self):
        ok = self.connector.connect(self._config(ssl_server_cert_dn="CN=db"))
        self.assertFalse(ok)

    def test_read_rejects_mutating_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "DELETE FROM assets", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_comments(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1 FROM dual -- nope", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_for_update(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT * FROM assets FOR UPDATE", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_dbms_lock_sleep(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT dbms_lock.sleep(5) FROM dual", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_structured_select(self):
        self.connector.connect(self._config(dry_run=True, current_schema="TRIM_READ"))
        payload = self.connector.read({
            "dry_run": True,
            "table": "ASSETS",
            "columns": ["ASSET_ID", "STATUS"],
            "where": {"LINE_ID": "LINE-01"},
            "order_by": [{"column": "UPDATED_AT", "direction": "DESC"}],
            "limit": 50,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["sql_preview"]
        self.assertIn('FROM "TRIM_READ"."ASSETS"', preview)
        self.assertIn('ORDER BY "UPDATED_AT" DESC', preview)
        self.assertIn('ROWNUM <= :b2', preview)

    def test_read_executes_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("ASSET_ID",), ("STATUS",)],
            "rows": [("A-1", "running"), ("A-2", "idle")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"arraysize": 200, "prefetchrows": 200, "fetch_lobs_as_strings": True}
        self.connector.source(host="oracle-db.internal", source_type="database", vendor="oracle")

        payload = self.connector.read({
            "sql": "SELECT ASSET_ID, STATUS FROM TRIM_READ.ASSETS WHERE LINE_ID = :1",
            "params": ["LINE-01"],
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(cursor.execute_calls[0][1], ["LINE-01"])
        self.assertEqual(cursor.arraysize, 200)
        self.assertEqual(cursor.prefetchrows, 200)

    def test_read_executes_named_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("ASSET_ID",), ("STATUS",)],
            "rows": [("A-1", "running")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"arraysize": 100, "prefetchrows": 100}
        self.connector.source(host="oracle-db.internal", source_type="database", vendor="oracle")

        payload = self.connector.read({
            "sql": "SELECT ASSET_ID, STATUS FROM TRIM_READ.ASSETS WHERE ASSET_ID = :asset_id",
            "named_params": {"asset_id": "A-1"},
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(cursor.execute_calls[0][1], {"asset_id": "A-1"})

    def test_test_runs_health_query(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("DB_NAME",), ("SERVICE_NAME",), ("SESSION_USER",), ("CURRENT_SCHEMA",), ("OK",)],
            "rows": [("XE", "XEPDB1", "TRIM_READER", "TRIM_READ", 1)],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"arraysize": 100, "prefetchrows": 100}
        self.connector.source(host="oracle-db.internal", source_type="database", vendor="oracle")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["DB_NAME"], "XE")
        validate_payload(payload)

    def test_discover_groups_columns(self):
        cursor = FakeCursor(execute_results=[{
            "rows": [
                ("TRIM_READ", "ASSETS", "TABLE", "ASSET_ID", "VARCHAR2", 1, "N"),
                ("TRIM_READ", "ASSETS", "TABLE", "STATUS", "VARCHAR2", 2, "Y"),
                ("TRIM_READ", "ASSET_EVENTS", "VIEW", "EVENT_ID", "NUMBER", 1, "N"),
            ]
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"discover_limit": 100, "discover_schemas": ["TRIM_READ"], "arraysize": 100, "prefetchrows": 100}

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["schema"], "TRIM_READ")
        self.assertEqual(items[0]["columns"][0]["name"], "ASSET_ID")
        self.assertEqual(cursor.execute_calls[0][1]["schema_1"], "TRIM_READ")

    def test_connect_uses_direct_dsn_and_redacts_host(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect, init_oracle_client=driver.init_oracle_client)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({
                "dsn": "(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST=oracle-db.internal)(PORT=1521))(CONNECT_DATA=(SERVICE_NAME=XEPDB1)))",
                "username": "trim_reader",
                "password": "secret",
            })

        self.assertTrue(ok)
        self.assertEqual(self.connector._last_source["host"], "dsn:redacted")
        self.assertEqual(driver.calls[0]["dsn"], "(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST=oracle-db.internal)(PORT=1521))(CONNECT_DATA=(SERVICE_NAME=XEPDB1)))")


if __name__ == "__main__":
    unittest.main()

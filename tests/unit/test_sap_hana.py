import types
import unittest
from unittest.mock import patch

from connectors.databases.sap_hana.connector import SapHanaConnector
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
        self.autocommit_value = None

    def cursor(self):
        return self.cursor_factory()

    def setautocommit(self, value):
        self.autocommit_value = value


class FakeDriver:
    def __init__(self, connection):
        self.connection = connection
        self.calls = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return self.connection


class TestSapHanaConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SapHanaConnector()

    def _config(self, **extra):
        config = {
            "host": "hana.internal",
            "port": 39015,
            "user": "TRIM_READER",
            "password": "secret",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            self.assertTrue(self.connector.connect(self._config(dry_run=True)))
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "sap_hana")
        self.assertNotIn("driver", self.connector._last_source)

    def test_connect_uses_hdbcli_and_applies_tls_kwargs(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(
                port=443,
                encrypt=True,
                ssl_validate_certificate=True,
                ssl_trust_store="/etc/ssl/certs/hana-ca.pem",
                ssl_hostname_in_certificate="hana.example.com",
                current_schema="PLANT",
                autocommit=False,
            ))

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "hdbcli")
        self.assertEqual(connection.autocommit_value, False)
        kwargs = driver.calls[0]
        self.assertEqual(kwargs["address"], "hana.internal")
        self.assertEqual(kwargs["port"], 443)
        self.assertEqual(kwargs["encrypt"], "true")
        self.assertEqual(kwargs["sslValidateCertificate"], "true")
        self.assertEqual(kwargs["sslTrustStore"], "/etc/ssl/certs/hana-ca.pem")
        self.assertEqual(kwargs["sslHostNameInCertificate"], "hana.example.com")
        self.assertEqual(kwargs["CURRENTSCHEMA"], "PLANT")

    def test_connect_accepts_username_alias(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({
                "host": "hana.internal",
                "username": "TRIM_READER",
                "password": "secret",
            })

        self.assertTrue(ok)
        self.assertEqual(driver.calls[0]["user"], "TRIM_READER")

    def test_connect_rejects_invalid_tls_combination(self):
        ok = self.connector.connect(self._config(encrypt=False, ssl_validate_certificate=True))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_parses_string_booleans(self):
        connection = FakeConnection(lambda: FakeCursor())
        driver = FakeDriver(connection)
        fake_module = types.SimpleNamespace(connect=driver.connect)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(
                encrypt="true",
                ssl_validate_certificate="false",
                reconnect="false",
                autocommit="false",
            ))

        self.assertTrue(ok)
        kwargs = driver.calls[0]
        self.assertEqual(kwargs["encrypt"], "true")
        self.assertEqual(kwargs["sslValidateCertificate"], "false")
        self.assertEqual(kwargs["reconnect"], "false")
        self.assertEqual(connection.autocommit_value, False)

    def test_connect_rejects_unsafe_current_schema(self):
        ok = self.connector.connect(self._config(current_schema="PLANT;DROP SCHEMA PROD"))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_rejects_mutating_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "DELETE FROM PLANT.ASSETS", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_multi_statement_sql(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1 FROM DUMMY; SELECT 2 FROM DUMMY", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_sql_comments(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT 1 FROM DUMMY -- comment", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_rejects_select_into(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"sql": "SELECT * INTO TMP_ASSETS FROM PLANT.ASSETS", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_dry_run_structured_select(self):
        self.connector.connect(self._config(dry_run=True, current_schema="PLANT"))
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
        self.assertIn('FROM "ASSETS"', preview)
        self.assertIn('ORDER BY "UPDATED_AT" DESC', preview)
        self.assertEqual(payload["data"]["metadata"]["schema"], "PLANT")

    def test_read_executes_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("ASSET_ID",), ("STATUS",)],
            "rows": [("A-1", "RUNNING"), ("A-2", "IDLE")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="hana.internal", source_type="database", vendor="sap_hana")

        payload = self.connector.read({
            "sql": "SELECT ASSET_ID, STATUS FROM PLANT.ASSETS WHERE LINE_ID = ? LIMIT ?",
            "params": ["LINE-01", 2],
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(cursor.execute_calls[0][1], ["LINE-01", 2])

    def test_read_executes_named_parameterized_sql(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("ASSET_ID",), ("STATUS",)],
            "rows": [("A-1", "RUNNING")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="hana.internal", source_type="database", vendor="sap_hana")

        payload = self.connector.read({
            "sql": "SELECT ASSET_ID, STATUS FROM PLANT.ASSETS WHERE ASSET_ID = :asset_id",
            "named_params": {"asset_id": "A-1"},
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 1)
        self.assertEqual(cursor.execute_calls[0][1], {"asset_id": "A-1"})

    def test_read_rejects_unsafe_structured_identifier(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "dry_run": True,
            "table": "ASSETS;DROP TABLE PROD",
        })
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_test_runs_health_query(self):
        cursor = FakeCursor(execute_results=[{
            "description": [("CURRENT_USER",), ("CURRENT_SCHEMA",), ("CURRENT_UTCTIMESTAMP",)],
            "rows": [("TRIM_READER", "PLANT", "2026-04-20T01:00:00Z")],
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector.source(host="hana.internal", source_type="database", vendor="sap_hana")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["CURRENT_SCHEMA"], "PLANT")
        validate_payload(payload)

    def test_discover_groups_tables_and_views(self):
        cursor = FakeCursor(execute_results=[{
            "rows": [
                ("PLANT", "ASSETS", "COLUMN", "ASSET_ID", "NVARCHAR", 1, "FALSE"),
                ("PLANT", "ASSETS", "COLUMN", "STATUS", "NVARCHAR", 2, "TRUE"),
                ("PLANT", "ACTIVE_ASSETS", "VIEW", "ASSET_ID", "NVARCHAR", 1, "FALSE"),
            ]
        }])
        connection = FakeConnection(lambda: cursor)
        self.connector.client = connection
        self.connector.connected = True
        self.connector._connect_config = {"discover_limit": 100, "discover_schemas": ["PLANT"]}

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["schema"], "PLANT")
        self.assertEqual(items[0]["columns"][0]["name"], "ASSET_ID")
        self.assertEqual(cursor.execute_calls[0][1], ("PLANT", 100))


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest.mock import patch
import xmlrpc.client

from connectors.erp.odoo.connector import OdooConnector
from core.schema import validate_payload


class FakeCommonProxy:
    def __init__(self, version_payload=None, uid=42):
        self.version_payload = version_payload or {
            "server_version": "17.0",
            "server_serie": "17.0",
            "protocol_version": 1,
        }
        self.uid = uid
        self.authenticate_calls = []

    def version(self):
        return dict(self.version_payload)

    def authenticate(self, db, username, password, context):
        self.authenticate_calls.append({
            "db": db,
            "username": username,
            "password": password,
            "context": context,
        })
        return self.uid


class FakeObjectProxy:
    def __init__(self, handler=None):
        self.calls = []
        self.handler = handler or self.default_handler

    def execute_kw(self, db, uid, password, model, method, args, kwargs):
        call = {
            "db": db,
            "uid": uid,
            "password": password,
            "model": model,
            "method": method,
            "args": args,
            "kwargs": kwargs,
        }
        self.calls.append(call)
        return self.handler(call)

    @staticmethod
    def default_handler(call):
        if call["model"] == "res.partner" and call["method"] == "search_read":
            return [{"id": 7, "name": "Agrolait"}]
        if call["method"] == "search_count":
            return 19
        if call["method"] == "search":
            return [7, 9]
        if call["method"] == "read":
            return [{"id": call["args"][0][0], "name": "SO001"}]
        if call["method"] == "fields_get":
            return {
                "name": {"string": "Name", "type": "char"},
                "email": {"string": "Email", "type": "char"},
            }
        if call["method"] == "check_access_rights":
            return True
        if call["model"] == "ir.model" and call["method"] == "search_read":
            return [{"model": "res.partner", "name": "Contact", "state": "base", "transient": False}]
        return [{"ok": True}]


class TestOdooConnector(unittest.TestCase):
    def setUp(self):
        self.connector = OdooConnector()
        self.common = FakeCommonProxy()
        self.object = FakeObjectProxy()

    def _proxy_factory(self, url, config):
        if url.endswith("/xmlrpc/2/common"):
            return self.common
        if url.endswith("/xmlrpc/2/object"):
            return self.object
        raise AssertionError(f"unexpected url {url}")

    def test_connect_success_with_password(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            ok = self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client["uid"], 42)
        self.assertEqual(self.common.authenticate_calls[0]["db"], "mycompany")

    def test_connect_supports_api_key_alias(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            ok = self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "api_key": "api-key-123",
            })
        self.assertTrue(ok)
        self.assertEqual(self.common.authenticate_calls[0]["password"], "api-key-123")

    def test_connect_rejects_invalid_base_url(self):
        ok = self.connector.connect({
            "base_url": "mycompany.odoo.com",
            "database": "mycompany",
            "username": "admin",
            "password": "secret",
        })
        self.assertFalse(ok)

    def test_read_dry_run(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({
            "dry_run": True,
            "mode": "search_read",
            "model": "res.partner",
            "domain": [["is_company", "=", True]],
            "fields": ["name", "email"],
            "limit": 5,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["request"]["method"], "search_read")

    def test_read_search_read(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({
            "mode": "search_read",
            "model": "res.partner",
            "domain": [["is_company", "=", True]],
            "fields": ["name"],
            "limit": 1,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["name"], "Agrolait")
        call = self.object.calls[-1]
        self.assertEqual(call["method"], "search_read")
        self.assertEqual(call["kwargs"]["limit"], 1)

    def test_read_search_count(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({
            "mode": "search_count",
            "model": "res.partner",
            "domain": [["customer_rank", ">", 0]],
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["count"], 19)
        self.assertEqual(payload["data"]["metadata"]["count"], 19)

    def test_read_search_maps_ids_and_exposes_request_metadata(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({
            "mode": "search",
            "model": "res.partner",
            "domain": [["customer_rank", ">", 0]],
            "limit": 3,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0], {"id": 7})
        self.assertEqual(payload["data"]["metadata"]["request"]["method"], "search")

    def test_read_fields_get(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({
            "mode": "fields_get",
            "model": "res.partner",
            "attributes": ["string", "type"],
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["field"], "email")

    def test_profile_support(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
                "profiles": {
                    "customers": {
                        "mode": "search_read",
                        "model": "res.partner",
                        "domain": [["customer_rank", ">", 0]],
                        "fields": ["name"],
                        "limit": 10
                    }
                }
            }))
        payload = self.connector.read({"profile": "customers"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "customers")

    def test_mutating_execute_kw_blocked_by_default(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({
            "mode": "execute_kw",
            "model": "res.partner",
            "method": "write",
            "args": [[7], {"name": "Mutated"}],
        })
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_test_reports_version_and_access(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["server_version"], "17.0")
        self.assertTrue(payload["data"]["records"][0]["read_access"])

    def test_discover_returns_profiles_models_and_fields(self):
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
                "profiles": {"customers": {"mode": "search_read", "model": "res.partner"}},
                "discover_models": ["res.partner"],
            }))
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "profiles")
        self.assertEqual(items[1]["type"], "server")
        self.assertEqual(items[2]["type"], "models")
        self.assertEqual(items[3]["type"], "model_fields")

    def test_fault_maps_to_auth_error(self):
        common = FakeCommonProxy()

        class FaultyObjectProxy(FakeObjectProxy):
            def execute_kw(self, db, uid, password, model, method, args, kwargs):
                raise xmlrpc.client.Fault(1, "AccessDenied: wrong login/password")

        self.common = common
        self.object = FaultyObjectProxy()
        with patch.object(OdooConnector, "_build_server_proxy", side_effect=self._proxy_factory):
            self.assertTrue(self.connector.connect({
                "base_url": "https://mycompany.odoo.com",
                "database": "mycompany",
                "username": "admin",
                "password": "secret",
            }))
        payload = self.connector.read({"mode": "search_read", "model": "res.partner"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "auth_error")


if __name__ == "__main__":
    unittest.main()

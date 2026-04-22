import datetime as dt
import sys
import types
import unittest
from unittest.mock import patch

from connectors.scada.kepware_opc_server.connector import KepwareOpcServerConnector
from core.errors import ReadError
from core.schema import validate_payload


class FakeVariant:
    def __init__(self, value, variant_type="Int32"):
        self.Value = value
        self.VariantType = variant_type


class FakeStatusCode:
    def __init__(self, name="Good"):
        self.name = name

    def __str__(self):
        return self.name


class FakeDataValue:
    def __init__(self, value, variant_type="Int32", status="Good"):
        self.Value = FakeVariant(value, variant_type)
        self.StatusCode = FakeStatusCode(status)
        self.SourceTimestamp = dt.datetime(2026, 4, 19, 22, 30, 0)
        self.ServerTimestamp = dt.datetime(2026, 4, 19, 22, 30, 1)


class FakeNode:
    def __init__(self, node_id, value=None, variant_type="Int32", status="Good", browse_name=None, display_name=None, node_class="Variable", children=None, fail_reads=None):
        self.nodeid = node_id
        self._value = value
        self._variant_type = variant_type
        self._status = status
        self._browse_name = browse_name or node_id.split(".")[-1]
        self._display_name = display_name or self._browse_name
        self._node_class = node_class
        self._children = list(children or [])
        self._fail_reads = list(fail_reads or [])

    def read_data_value(self):
        if self._fail_reads:
            result = self._fail_reads.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        return FakeDataValue(self._value, self._variant_type, self._status)

    def read_browse_name(self):
        return self._browse_name

    def read_display_name(self):
        return self._display_name

    def read_data_type_as_variant_type(self):
        return self._variant_type

    def read_node_class(self):
        return self._node_class

    def get_children(self):
        return list(self._children)


class FakeEndpoint:
    def __init__(self, url, mode="SignAndEncrypt", policy="http://opcfoundation.org/UA/SecurityPolicy#Basic256Sha256", level=3):
        self.EndpointUrl = url
        self.SecurityMode = mode
        self.SecurityPolicyUri = policy
        self.SecurityLevel = level


class FakeClient:
    def __init__(self, url, timeout):
        self.url = url
        self.timeout = timeout
        self.connected = False
        self.user = None
        self.password = None
        self.security_string = None
        self.session_timeout = None
        self.name = None
        self.application_uri = None
        self.connect_results = [True]
        self.disconnect_calls = 0
        self.nodes = {}
        self.endpoints = [FakeEndpoint(url)]
        self.namespace_array = ["http://opcfoundation.org/UA/", "urn:trim:kepware:test"]

    def set_user(self, value):
        self.user = value

    def set_password(self, value):
        self.password = value

    def set_security_string(self, value):
        self.security_string = value

    def connect(self):
        result = self.connect_results.pop(0) if self.connect_results else True
        if isinstance(result, Exception):
            raise result
        self.connected = True
        return result

    def disconnect(self):
        self.connected = False
        self.disconnect_calls += 1

    def get_node(self, node_id):
        if node_id not in self.nodes:
            raise KeyError(node_id)
        return self.nodes[node_id]

    def connect_and_get_server_endpoints(self):
        return self.endpoints

    def get_namespace_array(self):
        return self.namespace_array


class TestKepwareOpcServerConnector(unittest.TestCase):
    def setUp(self):
        self.c = KepwareOpcServerConnector()

    def test_connect_dry_run_builds_default_kepware_endpoint(self):
        ok = self.c.connect({"host": "10.0.0.15", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.config["endpoint"], "opc.tcp://10.0.0.15:49320")
        self.assertEqual(self.c.config["auth_mode"], "anonymous")
        self.assertEqual(self.c._last_source["vendor"], "kepware")
        self.assertEqual(self.c._last_source["protocol"], "opcua")

    def test_connect_live_sets_username_password_and_security(self):
        fake_client = FakeClient("opc.tcp://kepware.local:49320", 15)
        fake_module = types.SimpleNamespace(Client=lambda url, timeout: fake_client)

        with patch.dict(sys.modules, {"asyncua.sync": fake_module}):
            ok = self.c.connect({
                "host": "kepware.local",
                "port": 49320,
                "username": "opcuser",
                "password": "secret",
                "security_mode": "SignAndEncrypt",
                "security_policy": "Basic256Sha256",
                "certificate_path": "/tmp/client.der",
                "private_key_path": "/tmp/client.pem",
                "server_certificate_path": "/tmp/server.der",
            })

        self.assertTrue(ok)
        self.assertTrue(self.c.connected)
        self.assertIs(self.c.client, fake_client)
        self.assertEqual(fake_client.user, "opcuser")
        self.assertEqual(fake_client.password, "secret")
        self.assertIn("Basic256Sha256,SignAndEncrypt,/tmp/client.der,/tmp/client.pem,/tmp/server.der", fake_client.security_string)

    def test_connect_rejects_secure_mode_without_cert_material(self):
        ok = self.c.connect({
            "host": "kepware.local",
            "security_mode": "Sign",
            "security_policy": "Basic256Sha256",
        })
        self.assertFalse(ok)
        self.assertFalse(self.c.connected)

    def test_read_dry_run_single_and_multiple_nodes(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True}))

        single = self.c.read({"node_id": "ns=2;s=Channel1.Device1.Tag1", "dry_run": True})
        self.assertEqual(single["status"], "ok")
        validate_payload(single)
        self.assertEqual(single["data"]["records"][0]["node_id"], "ns=2;s=Channel1.Device1.Tag1")

        multi = self.c.read({"node_ids": ["ns=2;s=Channel1.Device1.Tag1", "ns=2;s=Channel1.Device1.Tag2"], "dry_run": True, "domain": "production"})
        self.assertEqual(multi["status"], "ok")
        self.assertEqual(multi["data"]["domain"], "production")
        self.assertEqual(len(multi["data"]["records"]), 2)

    def test_read_live_returns_partial_when_some_nodes_fail(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True}))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        client.nodes = {
            "ns=2;s=Good": FakeNode("ns=2;s=Good", value=123, browse_name="Good", display_name="Good"),
            "ns=2;s=Bad": FakeNode("ns=2;s=Bad", fail_reads=[ReadError("Tag missing")]),
        }
        self.c.client = client

        payload = self.c.read({"node_ids": ["ns=2;s=Good", "ns=2;s=Bad"]})

        self.assertEqual(payload["status"], "partial")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_read_live_can_use_profile(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True, "profiles": {"line_1": {"domain": "production", "node_ids": ["ns=2;s=Line1.Count"]}}}))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        client.nodes = {"ns=2;s=Line1.Count": FakeNode("ns=2;s=Line1.Count", value=99, browse_name="Count")}
        self.c.client = client

        payload = self.c.read({"profile": "line_1"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["metadata"]["profile"], "line_1")
        self.assertEqual(payload["data"]["metadata"]["query_node_ids"], ["ns=2;s=Line1.Count"])
        self.assertEqual(payload["data"]["records"][0]["value"], 99)

    def test_read_reconnects_after_transient_failure(self):
        first_client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        first_client.nodes = {
            "ns=2;s=Tag1": FakeNode("ns=2;s=Tag1", fail_reads=[RuntimeError("socket reset")]),
        }
        second_client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        second_client.nodes = {
            "ns=2;s=Tag1": FakeNode("ns=2;s=Tag1", value=77),
        }
        clients = [first_client, second_client]
        fake_module = types.SimpleNamespace(Client=lambda url, timeout: clients.pop(0))

        with patch.dict(sys.modules, {"asyncua.sync": fake_module}):
            self.assertTrue(self.c.connect({"host": "10.0.0.15", "max_retries": 0}))
            payload = self.c.read({"node_id": "ns=2;s=Tag1"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertEqual(first_client.disconnect_calls, 1)
        self.assertIs(self.c.client, second_client)

    def test_test_returns_connected_payload(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True}))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        self.c.client = client

        payload = self.c.test()

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")
        self.assertEqual(payload["data"]["metadata"]["protocol"], "opcua")
        self.assertEqual(payload["data"]["metadata"]["server_type"], "kepware_kepserverex")
        self.assertEqual(payload["data"]["records"][0]["endpoint_count"], 1)
        self.assertEqual(payload["data"]["records"][0]["namespace_count"], 2)

    def test_discover_dry_run_explains_kepware_relation(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True}))

        items = self.c.discover()

        self.assertEqual(items[0]["type"], "notes")
        self.assertIn("OPC UA", items[0]["relation"][0])
        self.assertEqual(items[1]["type"], "browse_preview")
        self.assertEqual(items[1]["metadata"]["mode"], "dry_run")

    def test_discover_live_browses_tree(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True, "browse_root_node_ids": ["i=85"], "browse_max_depth": 2}))
        self.c.connected = True
        self.c.config["dry_run"] = False

        tag = FakeNode("ns=2;s=Channel1.Device1.Tag1", value=12, browse_name="Tag1")
        device = FakeNode("ns=2;s=Device1", browse_name="Device1", node_class="Object", children=[tag])
        root = FakeNode("i=85", browse_name="Objects", node_class="Object", children=[device])
        client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        client.nodes = {"i=85": root}
        self.c.client = client

        items = self.c.discover()

        self.assertEqual(items[1]["type"], "browse_preview")
        browsed = items[1]["items"]
        self.assertEqual(browsed[0]["node_id"], "i=85")
        self.assertEqual(browsed[-1]["browse_name"], "Tag1")
        self.assertEqual(items[1]["metadata"]["count"], 3)
        self.assertEqual(items[1]["metadata"]["server_type"], "kepware_kepserverex")

    def test_discover_honors_discover_max_nodes_limit(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True, "browse_root_node_ids": ["i=85"], "browse_max_depth": 3, "discover_max_nodes": 2}))
        self.c.connected = True
        self.c.config["dry_run"] = False

        tag = FakeNode("ns=2;s=Channel1.Device1.Tag1", value=12, browse_name="Tag1")
        device = FakeNode("ns=2;s=Device1", browse_name="Device1", node_class="Object", children=[tag])
        root = FakeNode("i=85", browse_name="Objects", node_class="Object", children=[device])
        client = FakeClient("opc.tcp://10.0.0.15:49320", 15)
        client.nodes = {"i=85": root}
        self.c.client = client

        items = self.c.discover()

        self.assertEqual(len(items[1]["items"]), 2)
        self.assertEqual(items[1]["metadata"]["discover_max_nodes"], 2)

    def test_connect_with_endpoint_derives_host(self):
        self.assertTrue(self.c.connect({"endpoint": "opc.tcp://kepware.local:49320", "dry_run": True}))
        self.assertEqual(self.c.config["host"], "kepware.local")

    def test_unknown_profile_returns_config_error(self):
        self.assertTrue(self.c.connect({"host": "10.0.0.15", "dry_run": True}))
        payload = self.c.read({"profile": "missing", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")


if __name__ == "__main__":
    unittest.main()

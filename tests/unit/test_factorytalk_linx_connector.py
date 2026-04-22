import datetime as dt
import sys
import types
import unittest
from unittest.mock import patch

from connectors.scada.factorytalk_linx.connector import FactoryTalkLinxConnector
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
        self.SourceTimestamp = dt.datetime(2026, 4, 20, 15, 0, 0)
        self.ServerTimestamp = dt.datetime(2026, 4, 20, 15, 0, 1)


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


class TestFactoryTalkLinxConnector(unittest.TestCase):
    def setUp(self):
        self.c = FactoryTalkLinxConnector()

    def test_connect_accepts_linx_aliases_and_sets_rockwell_source(self):
        ok = self.c.connect({
            "factorytalk_linx_host": "linx.local",
            "factorytalk_linx_port": 4841,
            "factorytalk_linx_family": "factorytalk_linx_gateway",
            "factorytalk_linx_surface": "gateway_opcua",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.config["endpoint"], "opc.tcp://linx.local:4841")
        self.assertEqual(self.c.config["factorytalk_linx_family"], "linx_gateway")
        self.assertEqual(self.c.config["factorytalk_linx_surface"], "opcua")
        self.assertEqual(self.c._last_source["vendor"], "rockwell_automation")
        self.assertEqual(self.c._last_source["product"], "factorytalk_linx")
        self.assertEqual(self.c._last_source["integration"], "northbound_opcua")
        self.assertEqual(self.c.config["preflight_summary"]["mode"], "dry_run")

    def test_connect_rejects_non_opcua_scope(self):
        ok = self.c.connect({
            "host": "linx.local",
            "factorytalk_linx_surface": "rest",
            "dry_run": True,
        })
        self.assertFalse(ok)
        self.assertFalse(self.c.connected)

    def test_connect_live_sets_username_password_and_security(self):
        fake_client = FakeClient("opc.tcp://linx.local:4840", 15)
        fake_module = types.SimpleNamespace(Client=lambda url, timeout: fake_client)

        with patch.dict(sys.modules, {"asyncua.sync": fake_module}):
            ok = self.c.connect({
                "linx_host": "linx.local",
                "username": "opcuser",
                "password": "secret",
                "security_mode": "SignAndEncrypt",
                "security_policy": "Basic256Sha256",
                "client_certificate_path": "/tmp/client.der",
                "client_private_key_path": "/tmp/client.pem",
                "server_certificate_path": "/tmp/server.der",
            })

        self.assertTrue(ok)
        self.assertIs(self.c.client, fake_client)
        self.assertEqual(fake_client.user, "opcuser")
        self.assertEqual(fake_client.password, "secret")
        self.assertIn("Basic256Sha256,SignAndEncrypt,/tmp/client.der,/tmp/client.pem,/tmp/server.der", fake_client.security_string)

    def test_read_dry_run_works_for_multiple_nodes(self):
        self.assertTrue(self.c.connect({"host": "linx.local", "dry_run": True}))

        payload = self.c.read({
            "node_ids": [
                "ns=2;s=[Shortcut]Program:MainProgram.Tag1",
                "ns=2;s=[Shortcut]Program:MainProgram.Tag2",
            ],
            "dry_run": True,
            "domain": "production",
        })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(len(payload["data"]["records"]), 2)
        validate_payload(payload)

    def test_read_live_returns_partial_when_some_nodes_fail(self):
        self.assertTrue(self.c.connect({"host": "linx.local", "dry_run": True}))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://linx.local:4840", 15)
        client.nodes = {
            "ns=2;s=Good": FakeNode("ns=2;s=Good", value=123, browse_name="Good", display_name="Good"),
            "ns=2;s=Bad": FakeNode("ns=2;s=Bad", fail_reads=[ReadError("Tag missing")]),
        }
        self.c.client = client

        payload = self.c.read({"node_ids": ["ns=2;s=Good", "ns=2;s=Bad"]})

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")
        validate_payload(payload)

    def test_read_reconnects_after_transient_failure(self):
        first_client = FakeClient("opc.tcp://linx.local:4840", 15)
        first_client.nodes = {
            "ns=2;s=Tag1": FakeNode("ns=2;s=Tag1", fail_reads=[RuntimeError("socket reset")]),
        }
        second_client = FakeClient("opc.tcp://linx.local:4840", 15)
        second_client.nodes = {
            "ns=2;s=Tag1": FakeNode("ns=2;s=Tag1", value=77),
        }
        clients = [first_client, second_client]
        fake_module = types.SimpleNamespace(Client=lambda url, timeout: clients.pop(0))

        with patch.dict(sys.modules, {"asyncua.sync": fake_module}):
            self.assertTrue(self.c.connect({"host": "linx.local", "max_retries": 0}))
            payload = self.c.read({"node_id": "ns=2;s=Tag1"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], 77)
        self.assertEqual(first_client.disconnect_calls, 1)
        self.assertIs(self.c.client, second_client)

    def test_test_returns_connected_payload(self):
        self.assertTrue(self.c.connect({"host": "linx.local", "dry_run": True}))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://linx.local:4840", 15)
        self.c.client = client

        payload = self.c.test()

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "connected")
        self.assertEqual(payload["source"]["vendor"], "rockwell_automation")
        self.assertEqual(payload["source"]["product"], "factorytalk_linx")
        self.assertEqual(payload["data"]["metadata"]["scope"], "factorytalk_linx_opcua")
        self.assertIn("preflight_summary", payload["data"]["metadata"])
        validate_payload(payload)

    def test_discover_dry_run_explains_linx_scope(self):
        self.assertTrue(self.c.connect({"host": "linx.local", "dry_run": True}))

        items = self.c.discover()

        self.assertEqual(items[0]["type"], "notes")
        self.assertEqual(items[0]["integration"], "factorytalk_linx_opcua")
        self.assertIn("northbound OPC UA exposure", items[0]["relation"][0])
        self.assertEqual(items[1]["type"], "browse_preview")
        self.assertEqual(items[1]["metadata"]["mode"], "dry_run")
        self.assertIn("preflight_summary", items[1]["metadata"])

    def test_discover_live_browses_tree(self):
        self.assertTrue(self.c.connect({"host": "linx.local", "dry_run": True, "browse_root_node_ids": ["i=85"], "browse_max_depth": 2}))
        self.c.connected = True
        self.c.config["dry_run"] = False

        tag = FakeNode("ns=2;s=[Shortcut]Program:MainProgram.Tag1", value=12, browse_name="Tag1")
        folder = FakeNode("ns=2;s=[Shortcut]Program:MainProgram", browse_name="MainProgram", node_class="Object", children=[tag])
        root = FakeNode("i=85", browse_name="Objects", node_class="Object", children=[folder])
        client = FakeClient("opc.tcp://linx.local:4840", 15)
        client.nodes = {"i=85": root}
        self.c.client = client

        items = self.c.discover()

        self.assertEqual(items[1]["type"], "browse_preview")
        self.assertEqual(items[1]["items"][0]["node_id"], "i=85")
        self.assertEqual(items[1]["items"][-1]["browse_name"], "Tag1")
        self.assertEqual(items[1]["metadata"]["count"], 3)

    def test_unknown_profile_returns_config_error(self):
        self.assertTrue(self.c.connect({"host": "linx.local", "dry_run": True}))
        payload = self.c.read({"profile": "missing", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")


if __name__ == "__main__":
    unittest.main()

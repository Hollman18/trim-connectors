import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from core.schema import validate_payload
from connectors.scada.siemens_wincc.connector import SiemensWinccConnector


class FakeNodeId:
    def __init__(self, value: str):
        self.value = value

    def to_string(self):
        return self.value


class FakeValueWrap:
    def __init__(self, value):
        self.Value = value


class FakeDataValue:
    def __init__(self, value):
        self.Value = FakeValueWrap(value)
        self.StatusCode = "Good"
        self.SourceTimestamp = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        self.ServerTimestamp = datetime(2026, 1, 1, 12, 0, 1, tzinfo=timezone.utc)


class FakeEndpoint:
    def __init__(self, url):
        self.EndpointUrl = url
        self.SecurityMode = "None"
        self.SecurityPolicyUri = "http://opcfoundation.org/UA/SecurityPolicy#None"
        self.SecurityLevel = 0


class FakeNode:
    def __init__(self, node_id, value=None, children=None, fail=False, browse_name=None, display_name=None):
        self.nodeid = FakeNodeId(node_id)
        self._value = value
        self._children = children or []
        self._fail = fail
        self._browse_name = browse_name or node_id.split(';')[-1]
        self._display_name = display_name or self._browse_name

    def get_data_value(self):
        if self._fail:
            raise RuntimeError("boom")
        return FakeDataValue(self._value)

    def read_value(self):
        if self._fail:
            raise RuntimeError("boom")
        return self._value

    def read_browse_name(self):
        return SimpleNamespace(Name=self._browse_name)

    def read_display_name(self):
        return SimpleNamespace(Text=self._display_name)

    def get_children(self):
        return self._children

    def read_node_class(self):
        return "Variable"


class FakeClient:
    def __init__(self, url, timeout):
        self.url = url
        self.timeout = timeout
        self.username = None
        self.password = None
        self.connected = False
        folder = FakeNode(
            "ns=3;s=Demo.Folder",
            children=[
                FakeNode("ns=3;s=Demo.Tag1", value=42, browse_name="Demo.Tag1", display_name="Demo Tag 1"),
                FakeNode("ns=3;s=Demo.Tag2", value=True, browse_name="Demo.Tag2", display_name="Demo Tag 2"),
            ],
            browse_name="Demo.Folder",
            display_name="Demo Folder",
        )
        self.nodes = SimpleNamespace(objects=FakeNode("i=85", children=[folder], browse_name="Objects", display_name="Objects"))
        self.map = {
            "ns=3;s=Demo.Tag1": FakeNode("ns=3;s=Demo.Tag1", value=42, browse_name="Demo.Tag1", display_name="Demo Tag 1"),
            "ns=3;s=Bad.Tag": FakeNode("ns=3;s=Bad.Tag", fail=True, browse_name="Bad.Tag", display_name="Bad Tag"),
            "i=85": self.nodes.objects,
        }

    def set_user(self, username):
        self.username = username

    def set_password(self, password):
        self.password = password

    def connect(self):
        self.connected = True
        return True

    def disconnect(self):
        self.connected = False

    def get_namespace_array(self):
        return ["http://opcfoundation.org/UA/", "urn:siemens:wincc"]

    def connect_and_get_server_endpoints(self):
        return [FakeEndpoint(self.url)]

    def get_node(self, node_id):
        return self.map[node_id]


class TestSiemensWinccConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SiemensWinccConnector()
        self.connector.client_factory = FakeClient

    def test_connect_dry_run(self):
        ok = self.connector.connect({"host": "wincc.local", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._config["endpoint"], "opc.tcp://wincc.local:4840")
        self.assertEqual(self.connector._session_meta["preflight_summary"]["mode"], "dry_run")

    def test_connect_live_fake_client(self):
        ok = self.connector.connect({"endpoint": "opc.tcp://wincc.local:4840", "username": "u", "password": "p"})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client.username, "u")
        self.assertEqual(self.connector.client.password, "p")
        self.assertEqual(self.connector._session_meta["preflight_summary"]["namespace_count"], 2)

    def test_test_payload_is_valid(self):
        self.connector.connect({"endpoint": "opc.tcp://wincc.local:4840"})
        payload = self.connector.test()
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["preflight_summary"]["endpoint_count"], 1)

    def test_read_dry_run_payload(self):
        self.connector.connect({"host": "wincc.local", "dry_run": True})
        payload = self.connector.read({"node_id": "ns=3;s=Demo.Tag1", "dry_run": True, "domain": "production"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["records"][0]["value"], 1)

    def test_read_partial_when_some_nodes_fail(self):
        self.connector.connect({"endpoint": "opc.tcp://wincc.local:4840"})
        payload = self.connector.read({"node_ids": ["ns=3;s=Demo.Tag1", "ns=3;s=Bad.Tag"]})
        validate_payload(payload)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_discover_returns_notes_and_nodes(self):
        self.connector.connect({"endpoint": "opc.tcp://wincc.local:4840", "discover_max_depth": 3, "discover_max_nodes": 10})
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "notes")
        self.assertEqual(items[1]["type"], "browse_preview")
        self.assertGreaterEqual(len(items[1]["items"]), 1)
        self.assertEqual(items[1]["items"][0]["node_id"], "i=85")

    def test_read_requires_node_id(self):
        self.connector.connect({"endpoint": "opc.tcp://wincc.local:4840"})
        payload = self.connector.read({})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_security_requires_cert_and_key(self):
        ok = self.connector.connect({"endpoint": "opc.tcp://wincc.local:4840", "security_mode": "sign"})
        self.assertFalse(ok)

    def test_profile_based_dry_run_read(self):
        ok = self.connector.connect({
            "host": "wincc.local",
            "dry_run": True,
            "profiles": {"line_1": {"domain": "production", "node_ids": ["ns=3;s=Demo.Tag1"]}},
        })
        self.assertTrue(ok)
        payload = self.connector.read({"profile": "line_1", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "line_1")


if __name__ == "__main__":
    unittest.main()

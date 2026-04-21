import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from core.schema import validate_payload
from connectors.scada.aveva_intouch.connector import AvevaIntouchConnector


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


class FakeNode:
    def __init__(self, node_id, value=None, children=None, fail=False, browse_name=None, display_name=None):
        self.nodeid = FakeNodeId(node_id)
        self._value = value
        self._children = children or []
        self._fail = fail
        self._browse_name = browse_name or node_id.split(";")[-1]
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
            "ns=2;s=Area1",
            children=[
                FakeNode("ns=2;s=Area1.Pump101.Speed", value=42.5, browse_name="Pump101.Speed", display_name="Pump101 Speed"),
                FakeNode("ns=2;s=Area1.Pump101.Run", value=True, browse_name="Pump101.Run", display_name="Pump101 Run"),
            ],
            browse_name="Area1",
            display_name="Area1",
        )
        self.nodes = SimpleNamespace(objects=FakeNode("i=85", children=[folder], browse_name="Objects", display_name="Objects"))
        self.map = {
            "ns=2;s=Area1.Pump101.Speed": FakeNode("ns=2;s=Area1.Pump101.Speed", value=42.5, browse_name="Pump101.Speed", display_name="Pump101 Speed"),
            "ns=2;s=Area1.BadTag": FakeNode("ns=2;s=Area1.BadTag", fail=True, browse_name="BadTag", display_name="Bad Tag"),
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
        return ["http://opcfoundation.org/UA/", "urn:aveva:intouch"]

    def get_node(self, node_id):
        return self.map[node_id]


class TestAvevaIntouchConnector(unittest.TestCase):
    def setUp(self):
        self.connector = AvevaIntouchConnector()
        self.connector.client_factory = FakeClient

    def _write_catalog_csv(self) -> str:
        handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        handle.write("tag,node_id,description,area,topic\n")
        handle.write("Area1.Pump101.Speed,ns=2;s=Area1.Pump101.Speed,Speed tag,Area1,TopicA\n")
        handle.write("Area1.BadTag,ns=2;s=Area1.BadTag,Bad tag,Area1,TopicA\n")
        handle.flush()
        handle.close()
        self.addCleanup(lambda: Path(handle.name).unlink(missing_ok=True))
        return handle.name

    def test_connect_dry_run_with_catalog(self):
        catalog = self._write_catalog_csv()
        ok = self.connector.connect({"host": "intouch.local", "dry_run": True, "tag_catalog_path": catalog})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(len(self.connector._tag_catalog), 2)
        self.assertEqual(self.connector._config["endpoint"], "opc.tcp://intouch.local:4840")

    def test_connect_live_fake_client(self):
        ok = self.connector.connect({"endpoint": "opc.tcp://intouch.local:4840", "username": "u", "password": "p"})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client.username, "u")
        self.assertEqual(self.connector.client.password, "p")

    def test_test_payload_is_valid(self):
        self.connector.connect({"endpoint": "opc.tcp://intouch.local:4840"})
        payload = self.connector.test()
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")

    def test_read_dry_run_uses_catalog_mapping(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"host": "intouch.local", "dry_run": True, "tag_catalog_path": catalog})
        payload = self.connector.read({"tag": "Area1.Pump101.Speed", "dry_run": True})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["node_id"], "ns=2;s=Area1.Pump101.Speed")

    def test_read_partial_when_some_tags_fail(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"endpoint": "opc.tcp://intouch.local:4840", "tag_catalog_path": catalog})
        payload = self.connector.read({"tags": ["Area1.Pump101.Speed", "Area1.BadTag"]})
        validate_payload(payload)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_discover_includes_catalog_preview(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"host": "intouch.local", "dry_run": True, "tag_catalog_path": catalog})
        nodes = self.connector.discover()
        catalog_items = [item for item in nodes if item.get("type") == "catalog_preview"]
        self.assertEqual(len(catalog_items), 1)
        self.assertEqual(catalog_items[0]["count"], 2)

    def test_profiles_json_string(self):
        self.connector.connect({
            "host": "intouch.local",
            "dry_run": True,
            "profiles": json.dumps({"main": {"tag": "Area1.Pump101.Speed", "domain": "production"}}),
        })
        payload = self.connector.read({"profile": "main", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")

    def test_security_requires_cert_and_key(self):
        ok = self.connector.connect({"endpoint": "opc.tcp://intouch.local:4840", "security_mode": "sign"})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

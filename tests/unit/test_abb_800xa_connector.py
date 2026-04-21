import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from core.schema import validate_payload
from connectors.scada.abb_800xa.connector import ABB800xAConnector


class FakeNodeId:
    def __init__(self, value: str):
        self.value = value

    def to_string(self):
        return self.value


class FakeValueWrap:
    def __init__(self, value):
        self.Value = value


class FakeDataValue:
    def __init__(self, value, ts=None):
        self.Value = FakeValueWrap(value)
        self.StatusCode = "Good"
        self.SourceTimestamp = ts or datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        self.ServerTimestamp = ts or datetime(2026, 1, 1, 12, 0, 1, tzinfo=timezone.utc)


class FakeNode:
    def __init__(self, node_id, value=None, children=None, fail=False, browse_name=None, display_name=None, history_values=None):
        self.nodeid = FakeNodeId(node_id)
        self._value = value
        self._children = children or []
        self._fail = fail
        self._browse_name = browse_name or node_id.split(";")[-1]
        self._display_name = display_name or self._browse_name
        self._history_values = list(history_values or [])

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

    def read_raw_history(self, starttime=None, endtime=None, numvalues=0, return_bounds=False):
        if self._fail:
            raise RuntimeError("history boom")
        return list(self._history_values)


class FakeEndpoint:
    def __init__(self, url):
        self.EndpointUrl = url
        self.SecurityMode = "Sign"
        self.SecurityPolicyUri = "http://opcfoundation.org/UA/SecurityPolicy#Basic256Sha256"
        self.SecurityLevel = 3


class FakeClient:
    def __init__(self, url, timeout):
        self.url = url
        self.timeout = timeout
        self.username = None
        self.password = None
        self.security_string = None
        self.connected = False
        folder = FakeNode(
            "ns=3;s=PlantA.Area1.Unit10",
            children=[
                FakeNode("ns=3;s=PlantA.Area1.Unit10.Motor101.Speed", value=42.5, browse_name="Motor101.Speed", display_name="Motor101 Speed"),
                FakeNode("ns=3;s=PlantA.Area1.Unit10.Motor101.Run", value=True, browse_name="Motor101.Run", display_name="Motor101 Run"),
            ],
            browse_name="Unit10",
            display_name="Unit10",
        )
        self.nodes = SimpleNamespace(objects=FakeNode("i=85", children=[folder], browse_name="Objects", display_name="Objects"))
        history = [
            FakeDataValue(10.1, datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)),
            FakeDataValue(10.2, datetime(2026, 1, 1, 10, 1, tzinfo=timezone.utc)),
        ]
        self.map = {
            "ns=3;s=PlantA.Area1.Unit10.Motor101.Speed": FakeNode("ns=3;s=PlantA.Area1.Unit10.Motor101.Speed", value=42.5, browse_name="Motor101.Speed", display_name="Motor101 Speed", history_values=history),
            "ns=3;s=PlantA.Area1.Unit10.BadTag": FakeNode("ns=3;s=PlantA.Area1.Unit10.BadTag", fail=True, browse_name="BadTag", display_name="Bad Tag"),
        }

    def set_user(self, username):
        self.username = username

    def set_password(self, password):
        self.password = password

    def set_security_string(self, value):
        self.security_string = value

    def connect(self):
        self.connected = True
        return True

    def disconnect(self):
        self.connected = False

    def get_namespace_array(self):
        return ["http://opcfoundation.org/UA/", "urn:abb:800xa"]

    def connect_and_get_server_endpoints(self):
        return [FakeEndpoint(self.url)]

    def get_node(self, node_id):
        return self.map[node_id]


class TestABB800xAConnector(unittest.TestCase):
    def setUp(self):
        self.connector = ABB800xAConnector()
        self.connector.client_factory = FakeClient

    def _write_catalog_csv(self) -> str:
        handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        handle.write("tag,aspect_path,node_id,description,site,area,controller,aspect,engineering_unit,history_enabled\n")
        handle.write("PlantA.Area1.Unit10.Motor101.Speed,PlantA.Area1.Unit10.Motor101.Speed,ns=3;s=PlantA.Area1.Unit10.Motor101.Speed,Motor speed,PlantA,Area1,AC800M-01,ProcessValue,rpm,true\n")
        handle.write("PlantA.Area1.Unit10.BadTag,PlantA.Area1.Unit10.BadTag,ns=3;s=PlantA.Area1.Unit10.BadTag,Bad tag,PlantA,Area1,AC800M-01,ProcessValue,rpm,false\n")
        handle.flush()
        handle.close()
        self.addCleanup(lambda: Path(handle.name).unlink(missing_ok=True))
        return handle.name

    def test_connect_dry_run_with_catalog(self):
        catalog = self._write_catalog_csv()
        ok = self.connector.connect({"host": "800xa.local", "dry_run": True, "tag_catalog_path": catalog, "family": "system_800xa"})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(len(self.connector._tag_catalog), 2)
        self.assertEqual(self.connector._config["endpoint"], "opc.tcp://800xa.local:4840")
        self.assertEqual(self.connector._config["family"], "system_800xa")

    def test_connect_live_fake_client(self):
        ok = self.connector.connect({"endpoint": "opc.tcp://800xa.local:4840", "username": "u", "password": "p", "family": "connectivity_server"})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.client.username, "u")
        self.assertEqual(self.connector.client.password, "p")

    def test_test_payload_is_valid(self):
        self.connector.connect({"endpoint": "opc.tcp://800xa.local:4840", "family": "system_800xa"})
        payload = self.connector.test()
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["family"], "system_800xa")

    def test_read_current_dry_run_uses_catalog_mapping(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"host": "800xa.local", "dry_run": True, "tag_catalog_path": catalog})
        payload = self.connector.read({"aspect_path": "PlantA.Area1.Unit10.Motor101.Speed", "dry_run": True})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["node_id"], "ns=3;s=PlantA.Area1.Unit10.Motor101.Speed")
        self.assertEqual(payload["data"]["records"][0]["controller"], "AC800M-01")

    def test_read_history_dry_run(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"host": "800xa.local", "dry_run": True, "tag_catalog_path": catalog})
        payload = self.connector.read({
            "operation": "history",
            "aspect_path": "PlantA.Area1.Unit10.Motor101.Speed",
            "start_time": "2026-04-19T00:00:00Z",
            "end_time": "2026-04-19T01:00:00Z",
            "dry_run": True,
        })
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["operation"], "history")
        self.assertGreaterEqual(len(payload["data"]["records"]), 3)

    def test_read_history_live_normalizes_samples(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"endpoint": "opc.tcp://800xa.local:4840", "tag_catalog_path": catalog})
        payload = self.connector.read({
            "operation": "history",
            "aspect_path": "PlantA.Area1.Unit10.Motor101.Speed",
            "start_time": "2026-01-01T10:00:00Z",
            "end_time": "2026-01-01T10:05:00Z",
            "num_values": 10,
        })
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["operation"], "history")
        self.assertEqual(payload["data"]["records"][0]["value"], 10.1)

    def test_read_partial_when_some_tags_fail(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"endpoint": "opc.tcp://800xa.local:4840", "tag_catalog_path": catalog})
        payload = self.connector.read({"aspect_paths": ["PlantA.Area1.Unit10.Motor101.Speed", "PlantA.Area1.Unit10.BadTag"]})
        validate_payload(payload)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_discover_includes_catalog_preview(self):
        catalog = self._write_catalog_csv()
        self.connector.connect({"host": "800xa.local", "dry_run": True, "tag_catalog_path": catalog})
        nodes = self.connector.discover()
        catalog_items = [item for item in nodes if item.get("type") == "catalog_preview"]
        self.assertEqual(len(catalog_items), 1)
        self.assertEqual(catalog_items[0]["count"], 2)

    def test_profiles_json_string(self):
        self.connector.connect({
            "host": "800xa.local",
            "dry_run": True,
            "profiles": json.dumps({"main": {"aspect_path": "PlantA.Area1.Unit10.Motor101.Speed", "domain": "production"}}),
        })
        payload = self.connector.read({"profile": "main", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")

    def test_security_requires_cert_and_key(self):
        ok = self.connector.connect({"endpoint": "opc.tcp://800xa.local:4840", "security_mode": "sign"})
        self.assertFalse(ok)

    def test_invalid_family_rejected(self):
        ok = self.connector.connect({"host": "800xa.local", "family": "unknown_family", "dry_run": True})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

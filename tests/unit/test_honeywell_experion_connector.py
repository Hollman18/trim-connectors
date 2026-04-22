import json
import tempfile
import unittest
from pathlib import Path

from connectors.plc.honeywell_experion.connector import HoneywellExperionConnector
from core.schema import validate_payload
from tests.unit.test_opcua_connector import FakeClient, FakeNode


class TestHoneywellExperionConnector(unittest.TestCase):
    def setUp(self):
        self.c = HoneywellExperionConnector()

    def _write_catalog_csv(self) -> str:
        handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
        handle.write("point_name,point_path,node_id,description,area,unit,controller,engineering_unit,aliases\n")
        handle.write("Area1.Unit101.PV,PlantA/Area1/Unit101/PV,ns=2;s=Area1.Unit101.PV,Process variable,Area1,Unit101,C200,bar,PV_ALIAS|POINT-101-PV\n")
        handle.write("Area1.Unit101.MODE,PlantA/Area1/Unit101/MODE,ns=2;s=Area1.Unit101.MODE,Mode,Area1,Unit101,C200,,MODE_ALIAS\n")
        handle.flush()
        handle.close()
        self.addCleanup(lambda: Path(handle.name).unlink(missing_ok=True))
        return handle.name

    def test_connect_dry_run_normalizes_experion_aliases_and_loads_catalog(self):
        catalog = self._write_catalog_csv()
        ok = self.c.connect({
            "server": "experion.local",
            "dry_run": True,
            "family": "experion_pks",
            "plant": "Plant-A",
            "system_name": "System-1",
            "cluster_name": "Cluster-A",
            "tag_catalog_path": catalog,
        })

        self.assertTrue(ok)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.config["endpoint"], "opc.tcp://experion.local:4840")
        self.assertEqual(self.c.config["experion_family"], "experion_pks")
        self.assertEqual(self.c.config["site"], "Plant-A")
        self.assertEqual(self.c.config["system"], "System-1")
        self.assertEqual(self.c.config["cluster"], "Cluster-A")
        self.assertEqual(self.c._last_source["vendor"], "honeywell")
        self.assertEqual(self.c._last_source["product"], "experion")
        self.assertEqual(self.c.config["catalog_records"], 2)

    def test_invalid_family_rejected(self):
        ok = self.c.connect({"host": "experion.local", "dry_run": True, "experion_family": "bad-family"})
        self.assertFalse(ok)
        self.assertFalse(self.c.connected)

    def test_read_accepts_point_aliases_and_enriches_from_catalog(self):
        catalog = self._write_catalog_csv()
        self.assertTrue(self.c.connect({"host": "experion.local", "dry_run": True, "tag_catalog_path": catalog}))

        single = self.c.read({"point_name": "PV_ALIAS", "dry_run": True})
        validate_payload(single)
        self.assertEqual(single["status"], "ok")
        self.assertEqual(single["data"]["records"][0]["node_id"], "ns=2;s=Area1.Unit101.PV")
        self.assertEqual(single["data"]["records"][0]["point_name"], "Area1.Unit101.PV")
        self.assertEqual(single["data"]["records"][0]["engineering_unit"], "bar")

        multi = self.c.read({"point_paths": ["PlantA/Area1/Unit101/PV", "PlantA/Area1/Unit101/MODE"], "dry_run": True})
        validate_payload(multi)
        self.assertEqual(multi["status"], "ok")
        self.assertEqual(len(multi["data"]["records"]), 2)
        self.assertEqual(multi["data"]["metadata"]["catalog_records"], 2)

    def test_profile_can_use_point_names_with_catalog_resolution(self):
        catalog = self._write_catalog_csv()
        self.assertTrue(self.c.connect({
            "host": "experion.local",
            "dry_run": True,
            "tag_catalog_path": catalog,
            "profiles": json.dumps({
                "unit101": {
                    "domain": "production",
                    "point_names": ["Area1.Unit101.PV"]
                }
            }),
        }))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://experion.local:4840", 15)
        client.nodes = {
            "ns=2;s=Area1.Unit101.PV": FakeNode("ns=2;s=Area1.Unit101.PV", value=321, browse_name="PV", display_name="PV"),
        }
        self.c.client = client

        payload = self.c.read({"profile": "unit101"})
        validate_payload(payload)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["records"][0]["value"], 321)
        self.assertEqual(payload["data"]["records"][0]["point_name"], "Area1.Unit101.PV")

    def test_test_enriches_payload_with_coverage_and_catalog_preview(self):
        catalog = self._write_catalog_csv()
        self.assertTrue(self.c.connect({"host": "experion.local", "dry_run": True, "system": "System-1", "tag_catalog_path": catalog}))
        payload = self.c.test()
        validate_payload(payload)

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["product"], "Honeywell Experion")
        self.assertEqual(payload["data"]["metadata"]["coverage"], "opcua_northbound_points")
        self.assertEqual(payload["data"]["metadata"]["catalog_records"], 2)
        self.assertEqual(len(payload["data"]["metadata"]["catalog_preview"]), 2)

    def test_discover_dry_run_includes_scope_notes_and_catalog_preview(self):
        catalog = self._write_catalog_csv()
        self.assertTrue(self.c.connect({"host": "experion.local", "dry_run": True, "point_namespace_hint": "Area1.Unit101", "tag_catalog_path": catalog}))

        items = self.c.discover()

        self.assertEqual(items[0]["type"], "notes")
        self.assertEqual(items[0]["product"], "Honeywell Experion")
        self.assertEqual(items[2]["type"], "catalog_preview")
        self.assertEqual(items[2]["count"], 2)
        self.assertEqual(items[3]["type"], "browse_preview")
        self.assertEqual(items[3]["metadata"]["coverage"], "opcua_northbound_points")


if __name__ == "__main__":
    unittest.main()

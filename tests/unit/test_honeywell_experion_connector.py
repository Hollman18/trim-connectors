import unittest

from connectors.plc.honeywell_experion.connector import HoneywellExperionConnector
from tests.unit.test_opcua_connector import FakeClient, FakeNode


class TestHoneywellExperionConnector(unittest.TestCase):
    def setUp(self):
        self.c = HoneywellExperionConnector()

    def test_connect_dry_run_normalizes_experion_aliases(self):
        ok = self.c.connect({
            "server": "experion.local",
            "dry_run": True,
            "family": "experion_pks",
            "plant": "Plant-A",
            "system_name": "System-1",
            "cluster_name": "Cluster-A",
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

    def test_invalid_family_rejected(self):
        ok = self.c.connect({"host": "experion.local", "dry_run": True, "experion_family": "bad-family"})
        self.assertFalse(ok)
        self.assertFalse(self.c.connected)

    def test_read_accepts_point_aliases(self):
        self.assertTrue(self.c.connect({"host": "experion.local", "dry_run": True}))

        single = self.c.read({"point_name": "ns=2;s=Area1.Unit101.PV", "dry_run": True})
        self.assertEqual(single["status"], "ok")
        self.assertEqual(single["data"]["records"][0]["node_id"], "ns=2;s=Area1.Unit101.PV")

        multi = self.c.read({"point_names": ["ns=2;s=Area1.Unit101.PV", "ns=2;s=Area1.Unit101.MODE"], "dry_run": True})
        self.assertEqual(multi["status"], "ok")
        self.assertEqual(len(multi["data"]["records"]), 2)

    def test_profile_can_use_point_names(self):
        self.assertTrue(self.c.connect({
            "host": "experion.local",
            "dry_run": True,
            "profiles": {
                "unit101": {
                    "domain": "production",
                    "point_names": ["ns=2;s=Area1.Unit101.PV"]
                }
            },
        }))
        self.c.connected = True
        self.c.config["dry_run"] = False
        client = FakeClient("opc.tcp://experion.local:4840", 15)
        client.nodes = {
            "ns=2;s=Area1.Unit101.PV": FakeNode("ns=2;s=Area1.Unit101.PV", value=321, browse_name="PV", display_name="PV"),
        }
        self.c.client = client

        payload = self.c.read({"profile": "unit101"})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["domain"], "production")
        self.assertEqual(payload["data"]["records"][0]["value"], 321)

    def test_test_enriches_payload_with_coverage(self):
        self.assertTrue(self.c.connect({"host": "experion.local", "dry_run": True, "system": "System-1"}))
        payload = self.c.test()

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["product"], "Honeywell Experion")
        self.assertEqual(payload["data"]["metadata"]["coverage"], "opcua_northbound_points")

    def test_discover_dry_run_includes_scope_notes(self):
        self.assertTrue(self.c.connect({"host": "experion.local", "dry_run": True, "point_namespace_hint": "Area1.Unit101"}))

        items = self.c.discover()

        self.assertEqual(items[0]["type"], "notes")
        self.assertEqual(items[0]["product"], "Honeywell Experion")
        self.assertEqual(items[2]["type"], "browse_preview")
        self.assertEqual(items[2]["metadata"]["coverage"], "opcua_northbound_points")


if __name__ == "__main__":
    unittest.main()

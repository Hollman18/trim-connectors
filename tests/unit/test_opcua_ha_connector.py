import unittest

from connectors.ot.opcua_ha.connector import OPCUAHAConnector
from tests.unit.test_opcua_connector import FakeClient, FakeNode
from core.schema import validate_payload


class TestOPCUAHAConnector(unittest.TestCase):
    def setUp(self):
        self.c = OPCUAHAConnector()

    def test_connect_uses_priority_order(self):
        primary = FakeClient("opc.tcp://10.0.0.10:4840", 15)
        secondary = FakeClient("opc.tcp://10.0.0.11:4840", 15)
        clients = [primary, secondary]
        self.c.client_factory = lambda url, timeout: clients.pop(0)

        ok = self.c.connect({
            "endpoints": [
                {"name": "secondary", "endpoint": "opc.tcp://10.0.0.11:4840", "priority": 2},
                {"name": "primary", "endpoint": "opc.tcp://10.0.0.10:4840", "priority": 1},
            ]
        })

        self.assertTrue(ok)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.config["endpoint"], "opc.tcp://10.0.0.10:4840")
        self.assertEqual(self.c.config["active_endpoint_name"], "primary")

    def test_connect_fails_over_when_primary_connect_fails(self):
        primary = FakeClient("opc.tcp://10.0.0.10:4840", 15)
        primary.connect_results = [RuntimeError("connection refused")]
        secondary = FakeClient("opc.tcp://10.0.0.11:4840", 15)
        clients = [primary, secondary]
        self.c.client_factory = lambda url, timeout: clients.pop(0)

        ok = self.c.connect({
            "endpoints": [
                {"name": "primary", "endpoint": "opc.tcp://10.0.0.10:4840", "priority": 1},
                {"name": "secondary", "endpoint": "opc.tcp://10.0.0.11:4840", "priority": 2},
            ]
        })

        self.assertTrue(ok)
        self.assertEqual(self.c.config["endpoint"], "opc.tcp://10.0.0.11:4840")
        self.assertEqual(self.c.config["active_endpoint_name"], "secondary")
        self.assertEqual(len(self.c.failover_events), 1)

    def test_read_fails_over_after_transient_error(self):
        first = FakeClient("opc.tcp://10.0.0.10:4840", 15)
        first.nodes = {
            "ns=2;s=Tag1": FakeNode("ns=2;s=Tag1", fail_reads=[RuntimeError("socket reset")]),
        }
        second = FakeClient("opc.tcp://10.0.0.11:4840", 15)
        second.nodes = {
            "ns=2;s=Tag1": FakeNode("ns=2;s=Tag1", value=42),
        }
        clients = [first, second]
        self.c.client_factory = lambda url, timeout: clients.pop(0)

        self.assertTrue(self.c.connect({
            "endpoints": [
                {"name": "primary", "endpoint": "opc.tcp://10.0.0.10:4840", "priority": 1},
                {"name": "secondary", "endpoint": "opc.tcp://10.0.0.11:4840", "priority": 2},
            ],
            "max_retries": 0,
        }))

        payload = self.c.read({"node_id": "ns=2;s=Tag1"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["value"], 42)
        self.assertEqual(payload["data"]["metadata"]["active_endpoint"], "opc.tcp://10.0.0.11:4840")
        self.assertGreaterEqual(payload["data"]["metadata"]["failover_count"], 1)

    def test_test_and_discover_include_ha_metadata(self):
        client = FakeClient("opc.tcp://10.0.0.10:4840", 15)
        tag = FakeNode("ns=2;s=Line1.Tag1", value=12, browse_name="Tag1")
        root = FakeNode("i=85", browse_name="Objects", node_class="Object", children=[tag])
        client.nodes = {"i=85": root}
        client.nodes = type("Nodes", (), {"objects": root})()
        client.get_node = lambda node_id: {"i=85": root}[node_id]
        self.c.client_factory = lambda url, timeout: client

        self.assertTrue(self.c.connect({
            "endpoints": [
                {"name": "primary", "endpoint": "opc.tcp://10.0.0.10:4840", "priority": 1},
            ]
        }))

        test_payload = self.c.test()
        discover_items = self.c.discover()

        self.assertEqual(test_payload["status"], "ok")
        self.assertTrue(test_payload["data"]["metadata"]["ha_enabled"])
        self.assertEqual(test_payload["data"]["metadata"]["active_endpoint_name"], "primary")
        self.assertEqual(discover_items[1]["metadata"]["active_endpoint_name"], "primary")

    def test_connect_rejects_invalid_endpoints_shape(self):
        ok = self.c.connect({"endpoints": {"bad": "shape"}})
        self.assertFalse(ok)
        self.assertFalse(self.c.connected)


if __name__ == "__main__":
    unittest.main()

import unittest

from connectors.integrations.unified_namespace.connector import UnifiedNamespaceConnector
from core.schema import validate_payload
from tests.unit.test_mqtt import FakeClient, FakeEvent, FakeMessage


class TestUnifiedNamespaceConnector(unittest.TestCase):
    def setUp(self):
        self.connector = UnifiedNamespaceConnector()

    def _config(self, **extra):
        config = {
            "host": "broker.internal",
            "port": 8883,
            "username": "trim-reader",
            "password": "secret",
            "tls": True,
            "ca_certs": "/etc/ssl/certs/ca-certificates.crt",
            "client_id": "trim-uns-01",
            "namespace_roots": ["uns"],
            "taxonomy_levels": ["site", "area", "line", "cell", "asset", "data_type"],
        }
        config.update(extra)
        return config

    def test_connect_dry_run_accepts_default_uns_shape(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertEqual(self.connector._uns_config["namespace_mode"], "mqtt_topic_taxonomy")
        self.assertEqual(self.connector._uns_config["namespace_roots"], ["uns"])

    def test_connect_rejects_duplicate_taxonomy_levels(self):
        ok = self.connector.connect(self._config(taxonomy_levels=["site", "site"]))
        self.assertFalse(ok)

    def test_read_builds_topics_from_uns_selectors(self):
        self.connector.connect(self._config(dry_run=True, default_selectors={"site": "plant1"}))
        payload = self.connector.read({
            "area": "assembly",
            "line": "line1",
            "asset": "robot7",
            "data_type": "state",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        topic_meta = payload["data"]["metadata"]["topics"][0]["topic"]
        self.assertEqual(topic_meta, "uns/plant1/assembly/line1/+/robot7/state")
        self.assertEqual(payload["data"]["metadata"]["uns_selector_map"]["site"], "plant1")
        validate_payload(payload)

    def test_read_enriches_records_with_namespace(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "topic": "uns/plant1/assembly/line1/cellA/robot7/telemetry",
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        namespace = payload["data"]["records"][0]["namespace"]
        self.assertEqual(namespace["namespace_root"], "uns")
        self.assertEqual(namespace["levels"]["site"], "plant1")
        self.assertEqual(namespace["levels"]["asset"], "robot7")
        self.assertEqual(namespace["levels"]["data_type"], "telemetry")

    def test_read_supports_data_type_alias_and_tail_segments(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "site": "plant1",
            "area": "assembly",
            "line": "line1",
            "cell": "cellA",
            "asset": "robot7",
            "measurement": "telemetry",
            "tail_segments": ["joint1", "temperature"],
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(
            payload["data"]["metadata"]["topics"][0]["topic"],
            "uns/plant1/assembly/line1/cellA/robot7/telemetry/joint1/temperature",
        )

    def test_read_supports_include_descendants_selector(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "site": "plant1",
            "area": "assembly",
            "line": "line1",
            "asset": "robot7",
            "data_type": "telemetry",
            "include_descendants": True,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["topics"][0]["topic"], "uns/plant1/assembly/line1/+/robot7/telemetry/#")
        self.assertTrue(payload["data"]["metadata"]["include_descendants"])

    def test_discover_dry_run_returns_shape_only(self):
        self.connector.connect(self._config(dry_run=True, discovery_topics=["uns/#"], include_descendants=True))
        payload = self.connector.discover()
        self.assertEqual(payload[0]["mode"], "dry_run")
        self.assertEqual(payload[0]["discovery_topics"], ["uns/#"])
        self.assertTrue(payload[0]["include_descendants"])

    def test_discover_live_samples_unique_topics(self):
        self.connector.connect(self._config(dry_run=True, discovery_topics=["uns/#"]))
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector._last_connect_mode = "live"
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector._drain_messages = lambda: None
        self.connector._message_queue.put(FakeMessage(topic="uns/plant1/assembly/line1/cellA/robot7/state", payload=b"1"))
        self.connector._message_queue.put(FakeMessage(topic="uns/plant1/assembly/line1/cellA/robot7/state", payload=b"2"))
        self.connector._message_queue.put(FakeMessage(topic="other/plant1/assembly/line1/cellA/robot7/telemetry", payload=b"3", qos=1))
        self.connector._message_queue.put(FakeMessage(topic="uns/plant1/assembly/line1/cellA/robot7/telemetry", payload=b"4", qos=1))

        payload = self.connector.discover()
        self.assertEqual(payload[0]["mode"], "live")
        self.assertEqual(payload[0]["unique_topics"], 3)
        self.assertEqual(len(payload[0]["topics"]), 3)
        self.assertEqual(payload[0]["topics"][0]["namespace"]["levels"]["asset"], "robot7")
        self.assertFalse(payload[0]["topics"][1]["namespace"]["matches_taxonomy"])
        self.assertEqual(self.connector.client.unsubscribe_calls[-1], ["uns/#"])

    def test_test_exposes_runtime_preflight_details(self):
        self.connector.connect(self._config(dry_run=True, discovery_topics=["uns/#"], include_descendants=True))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["data"]["records"][0]["include_descendants"])
        self.assertEqual(payload["data"]["records"][0]["discovery_topics"], ["uns/#"])
        self.assertEqual(payload["data"]["metadata"]["namespace_mode"], "mqtt_topic_taxonomy")

    def test_read_returns_config_error_for_invalid_levels_object(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"levels": ["bad"], "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")


if __name__ == "__main__":
    unittest.main()

import struct
import unittest

from connectors.iot.mqtt_sparkplug_b.connector import MqttSparkplugBConnector
from core.schema import validate_payload
from tests.unit.test_mqtt import FakeClient, FakeEvent, FakeMessage


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        to_write = value & 0x7F
        value >>= 7
        if value:
            out.append(to_write | 0x80)
        else:
            out.append(to_write)
            return bytes(out)


def _field_varint(field: int, value: int) -> bytes:
    return _varint((field << 3) | 0) + _varint(value)


def _field_fixed32(field: int, value: float) -> bytes:
    return _varint((field << 3) | 5) + struct.pack("<f", value)


def _field_len(field: int, payload: bytes) -> bytes:
    return _varint((field << 3) | 2) + _varint(len(payload)) + payload


def build_sample_payload() -> bytes:
    metric = b"".join(
        [
            _field_len(1, b"Demo/Temperature"),
            _field_varint(2, 1),
            _field_varint(3, 1710000000001),
            _field_varint(4, 9),
            _field_fixed32(12, 21.5),
        ]
    )
    return b"".join(
        [
            _field_varint(1, 1710000000000),
            _field_len(2, metric),
            _field_varint(3, 7),
            _field_len(4, b"demo-payload"),
        ]
    )


class TestMqttSparkplugBConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MqttSparkplugBConnector()

    def _config(self, **extra):
        config = {
            "host": "broker.internal",
            "port": 8883,
            "username": "trim-reader",
            "password": "secret",
            "tls": True,
            "ca_certs": "/etc/ssl/certs/ca-certificates.crt",
            "client_id": "trim-spb-01",
            "namespace": "spBv1.0",
            "group_id": "site-a",
            "edge_node_id": "+",
            "device_id": "+",
            "read_message_types": ["NBIRTH", "DBIRTH", "NDATA", "DDATA"],
        }
        config.update(extra)
        return config

    def test_connect_dry_run_accepts_valid_defaults(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertEqual(self.connector._spb_config["namespace"], "spBv1.0")
        self.assertEqual(self.connector._spb_config["group_id"], "site-a")

    def test_connect_rejects_invalid_message_type(self):
        ok = self.connector.connect(self._config(read_message_types=["BADTYPE"]))
        self.assertFalse(ok)

    def test_read_dry_run_builds_device_topic(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read(
            {
                "group_id": "site-a",
                "edge_node_id": "edge-01",
                "device_id": "device-01",
                "message_types": ["DDATA"],
                "dry_run": True,
            }
        )
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["topics"][0]["topic"], "spBv1.0/site-a/DDATA/edge-01/device-01")
        self.assertEqual(payload["data"]["records"][0]["payload_type"], "sparkplug_b")
        self.assertEqual(payload["data"]["records"][0]["sparkplug"]["message_type"], "DDATA")

    def test_message_to_record_decodes_manual_sparkplug_payload(self):
        self.connector.connect(self._config(dry_run=True))
        message = FakeMessage(
            topic="spBv1.0/site-a/DDATA/edge-01/device-01",
            payload=build_sample_payload(),
            qos=1,
            mid=7,
        )
        record = self.connector._message_to_record(message, {"protobuf_decode_mode": "manual"})
        self.assertEqual(record["payload_type"], "sparkplug_b")
        self.assertEqual(record["sparkplug"]["group_id"], "site-a")
        self.assertEqual(record["sparkplug"]["device_id"], "device-01")
        self.assertEqual(record["payload"]["seq"], 7)
        self.assertEqual(record["payload"]["metric_count"], 1)
        self.assertEqual(record["payload"]["metrics"][0]["name"], "Demo/Temperature")
        self.assertAlmostEqual(record["payload"]["metrics"][0]["value"], 21.5, places=1)

    def test_read_live_enriches_metadata_and_records(self):
        self.connector.connect(self._config(dry_run=True))
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector._last_connect_mode = "live"
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector._drain_messages = lambda: None
        self.connector.source(host="broker.internal", source_type="broker", vendor="generic")
        self.connector._message_queue.put(
            FakeMessage(topic="spBv1.0/site-a/DDATA/edge-01/device-01", payload=build_sample_payload(), qos=1, mid=8)
        )

        payload = self.connector.read(
            {
                "group_id": "site-a",
                "edge_node_id": "edge-01",
                "device_id": "device-01",
                "message_types": ["DDATA"],
                "max_messages": 1,
                "read_timeout_seconds": 0.01,
            }
        )
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["sparkplug_records"], 1)
        self.assertEqual(payload["data"]["metadata"]["decoded_metric_total"], 1)
        self.assertEqual(payload["data"]["records"][0]["sparkplug"]["message_type"], "DDATA")
        self.assertEqual(self.connector.client.unsubscribe_calls[-1], ["spBv1.0/site-a/DDATA/edge-01/device-01"])

    def test_read_supports_state_topic_building(self):
        self.connector.connect(self._config(dry_run=True, include_state_topic=True, scada_host_id="scada-01"))
        payload = self.connector.read({"message_types": ["STATE"], "include_state_topic": True, "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["topics"][0]["topic"], "STATE/scada-01")
        self.assertEqual(payload["data"]["metadata"]["requested_max_messages"], 1)
        self.assertEqual(payload["data"]["metadata"]["sparkplug_records"], 1)
        self.assertTrue(payload["data"]["records"][0]["sparkplug"]["is_state_topic"])

    def test_test_and_discover_expose_runtime_preflight_details(self):
        self.connector.connect(self._config(dry_run=True, include_state_topic=True, scada_host_id="scada-01"))
        test_payload = self.connector.test()
        self.assertEqual(test_payload["status"], "ok")
        self.assertEqual(test_payload["data"]["records"][0]["protobuf_decode_mode"], "auto")
        self.assertEqual(test_payload["data"]["metadata"]["state_topic_prefix"], "STATE")

        discover_payload = self.connector.discover()
        self.assertEqual(discover_payload[0]["mode"], "dry_run")
        self.assertTrue(discover_payload[0]["include_state_topic"])
        self.assertEqual(discover_payload[0]["state_topic_prefix"], "STATE")

    def test_discover_live_samples_unique_topics(self):
        self.connector.connect(self._config(dry_run=True))
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector._last_connect_mode = "live"
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector._drain_messages = lambda: None
        self.connector._message_queue.put(FakeMessage(topic="spBv1.0/site-a/NBIRTH/edge-01", payload=build_sample_payload()))
        self.connector._message_queue.put(FakeMessage(topic="spBv1.0/site-a/NBIRTH/edge-01", payload=build_sample_payload()))
        self.connector._message_queue.put(FakeMessage(topic="spBv1.0/site-a/DDATA/edge-01/device-01", payload=build_sample_payload(), qos=1))

        payload = self.connector.discover()
        self.assertEqual(payload[0]["mode"], "live")
        self.assertEqual(payload[0]["unique_topics"], 2)
        self.assertEqual(payload[0]["max_discovered_entities"], 100)
        self.assertEqual(payload[0]["topics"][0]["sparkplug"]["matches_sparkplug"], True)


if __name__ == "__main__":
    unittest.main()

import sys
import types
import unittest
from unittest.mock import patch

from connectors.integrations.apache_kafka.connector import ApacheKafkaConnector
from core.schema import validate_payload


class SimpleObject:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class FakeKafkaError:
    def __init__(self, message):
        self.message = message

    def __str__(self):
        return self.message


class FakeKafkaException(Exception):
    pass


class FakeTopicPartition:
    def __init__(self, topic, partition, offset=None):
        self.topic = topic
        self.partition = partition
        self.offset = offset


class FakeMessage:
    def __init__(self, topic, partition, offset, value=b"", key=b"", headers=None, timestamp_ms=1713571200000, error=None):
        self._topic = topic
        self._partition = partition
        self._offset = offset
        self._value = value
        self._key = key
        self._headers = headers or []
        self._timestamp_ms = timestamp_ms
        self._error = error

    def topic(self):
        return self._topic

    def partition(self):
        return self._partition

    def offset(self):
        return self._offset

    def value(self):
        return self._value

    def key(self):
        return self._key

    def headers(self):
        return list(self._headers)

    def timestamp(self):
        return (0, self._timestamp_ms)

    def error(self):
        return self._error


class FakeConsumer:
    instances = []

    def __init__(self, config):
        self.config = config
        self.poll_responses = []
        self.subscribe_calls = []
        self.assign_calls = []
        self.unsubscribe_calls = 0
        self.unassign_calls = 0
        self.close_calls = 0
        self.watermark_map = {}
        FakeConsumer.instances.append(self)

    def list_topics(self, topic=None, timeout=None):
        return FakeAdminClient.shared_metadata_for(topic)

    def get_watermark_offsets(self, topic_partition, timeout=None, cached=False):
        key = (topic_partition.topic, topic_partition.partition)
        if key not in self.watermark_map:
            raise FakeKafkaException(f"Unknown topic/partition: {key}")
        return self.watermark_map[key]

    def poll(self, timeout=None):
        if self.poll_responses:
            return self.poll_responses.pop(0)
        return None

    def subscribe(self, topics):
        self.subscribe_calls.append(list(topics))

    def unsubscribe(self):
        self.unsubscribe_calls += 1

    def assign(self, partitions):
        self.assign_calls.append(list(partitions))

    def unassign(self):
        self.unassign_calls += 1

    def close(self):
        self.close_calls += 1


class FakeAdminClient:
    instances = []
    metadata = None

    def __init__(self, config):
        self.config = config
        self.calls = []
        FakeAdminClient.instances.append(self)

    @classmethod
    def shared_metadata_for(cls, topic=None):
        if topic is None:
            return cls.metadata
        topics = getattr(cls.metadata, "topics", {}) or {}
        if topic in topics:
            return SimpleObject(cluster_id=getattr(cls.metadata, "cluster_id", None), brokers=getattr(cls.metadata, "brokers", {}), topics={topic: topics[topic]})
        return SimpleObject(cluster_id=getattr(cls.metadata, "cluster_id", None), brokers=getattr(cls.metadata, "brokers", {}), topics={})

    def list_topics(self, topic=None, timeout=None):
        self.calls.append({"topic": topic, "timeout": timeout})
        return self.shared_metadata_for(topic)


class TestApacheKafkaConnector(unittest.TestCase):
    def setUp(self):
        self.connector = ApacheKafkaConnector()
        FakeAdminClient.instances = []
        FakeConsumer.instances = []
        FakeAdminClient.metadata = SimpleObject(
            cluster_id="cluster-1",
            brokers={
                1: SimpleObject(id=1, host="broker1", port=9092),
                2: SimpleObject(id=2, host="broker2", port=9092),
            },
            topics={
                "factory.events": SimpleObject(
                    topic="factory.events",
                    internal=False,
                    error=None,
                    partitions={
                        0: SimpleObject(id=0, leader=1, replicas=[1, 2], isrs=[1], error=None),
                        1: SimpleObject(id=1, leader=2, replicas=[1, 2], isrs=[2], error=None),
                    },
                ),
                "__consumer_offsets": SimpleObject(
                    topic="__consumer_offsets",
                    internal=True,
                    error=None,
                    partitions={0: SimpleObject(id=0, leader=1, replicas=[1], isrs=[1], error=None)},
                ),
            },
        )

    def _patch_sdk(self):
        ck = types.ModuleType("confluent_kafka")
        ck.Consumer = FakeConsumer
        ck.TopicPartition = FakeTopicPartition
        ck.KafkaException = FakeKafkaException
        ck.KafkaError = FakeKafkaError
        admin = types.ModuleType("confluent_kafka.admin")
        admin.AdminClient = FakeAdminClient
        return patch.dict(sys.modules, {"confluent_kafka": ck, "confluent_kafka.admin": admin})

    def test_connect_dry_run(self):
        ok = self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events", "dry_run": True})
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_connect_mode, "dry_run")

    def test_connect_live_topic_check(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                ok = self.connector.connect({
                    "bootstrap_servers": "broker1:9092,broker2:9092",
                    "topic": "factory.events",
                    "connect_check": "topic",
                })

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(FakeAdminClient.instances[0].config["bootstrap.servers"], "broker1:9092,broker2:9092")
        self.assertEqual(self.connector._last_connect_details["partition_count"], 2)

    def test_connect_rejects_missing_sasl_credentials(self):
        ok = self.connector.connect({
            "bootstrap_servers": "broker1:9092",
            "security_protocol": "SASL_SSL",
            "sasl_mechanism": "SCRAM-SHA-512",
            "sasl_username": "reader",
        })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_consume_returns_ok(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            consumer = self.connector._ensure_consumer()
            consumer.poll_responses = [
                FakeMessage("factory.events", 0, 10, value=b'{"value":1}', key=b"k1", headers=[("source", b"plc")]),
                None,
            ]
            payload = self.connector.read({"mode": "consume", "topic": "factory.events", "max_messages": 1, "read_timeout_seconds": 0.2, "poll_timeout_seconds": 0.01})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["topic"], "factory.events")
        self.assertEqual(payload["data"]["records"][0]["key"], "k1")
        self.assertEqual(payload["data"]["records"][0]["headers"]["source"], "plc")
        self.assertEqual(consumer.subscribe_calls[0], ["factory.events"])
        self.assertEqual(consumer.unsubscribe_calls, 1)

    def test_read_consume_returns_partial_when_under_target(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            consumer = self.connector._ensure_consumer()
            consumer.poll_responses = [FakeMessage("factory.events", 0, 10, value=b"hello", key=b"k1")]
            payload = self.connector.read({"mode": "consume", "topic": "factory.events", "max_messages": 2, "read_timeout_seconds": 0.1, "poll_timeout_seconds": 0.01})

        self.assertEqual(payload["status"], "partial")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["received_messages"], 1)

    def test_read_partition_offsets(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            consumer = self.connector._ensure_consumer()
            consumer.watermark_map = {
                ("factory.events", 0): (0, 101),
                ("factory.events", 1): (5, 205),
            }
            payload = self.connector.read({"mode": "partition_offsets", "topic": "factory.events"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(len(payload["data"]["records"]), 2)
        self.assertEqual(payload["data"]["records"][1]["high_watermark"], 205)

    def test_read_topic_metadata(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            payload = self.connector.read({"mode": "topic_metadata", "topic": "factory.events"})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["partition_count"], 2)

    def test_read_binary_payload_uses_base64(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            consumer = self.connector._ensure_consumer()
            consumer.poll_responses = [FakeMessage("factory.events", 0, 10, value=b"\xff\x00\x10")]
            payload = self.connector.read({"mode": "consume", "topic": "factory.events", "max_messages": 1, "read_timeout_seconds": 0.1, "poll_timeout_seconds": 0.01})

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value_encoding"], "base64")
        self.assertEqual(payload["data"]["records"][0]["value"], "/wAQ")

    def test_test_and_discover(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            consumer = self.connector._ensure_consumer()
            consumer.watermark_map = {("factory.events", 0): (0, 101), ("factory.events", 1): (5, 205)}
            test_payload = self.connector.test()
            discovered = self.connector.discover()

        self.assertEqual(test_payload["status"], "ok")
        validate_payload(test_payload)
        entity_types = {item["entity_type"] for item in discovered}
        self.assertIn("broker", entity_types)
        self.assertIn("topic", entity_types)
        self.assertIn("partition", entity_types)
        self.assertIn("group", entity_types)
        self.assertFalse(any(item.get("name") == "__consumer_offsets" for item in discovered if item.get("entity_type") == "topic"))

    def test_discover_can_include_internal_topics(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "include_internal_topics": True}))
            discovered = self.connector.discover()

        topic_names = {item.get("name") for item in discovered if item.get("entity_type") == "topic"}
        self.assertIn("__consumer_offsets", topic_names)

    def test_read_missing_topic_maps_to_read_error(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            payload = self.connector.read({"mode": "topic_metadata", "topic": "missing.topic"})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_read_consume_ignores_partition_eof_messages(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            consumer = self.connector._ensure_consumer()
            consumer.poll_responses = [
                FakeMessage("factory.events", 0, 10, error=FakeKafkaError("Partition EOF")),
                FakeMessage("factory.events", 0, 11, value=b"hello"),
            ]
            payload = self.connector.read({"mode": "consume", "topic": "factory.events", "max_messages": 1, "read_timeout_seconds": 0.1, "poll_timeout_seconds": 0.01})

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["partition_eof_events"], 1)
        self.assertEqual(payload["data"]["records"][0]["offset"], 11)

    def test_read_rejects_offset_without_partition(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight_bootstrap_servers", return_value=None):
                self.assertTrue(self.connector.connect({"bootstrap_servers": "broker1:9092", "topic": "factory.events"}))
            payload = self.connector.read({"mode": "consume", "topic": "factory.events", "offset": 10})

        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_connect_redacts_password_in_logs(self):
        captured = []

        def fake_log(level, event, **context):
            captured.append((level, event, context))

        with patch("connectors.integrations.apache_kafka.connector.log_event", side_effect=fake_log):
            self.connector.connect({
                "bootstrap_servers": "broker1:9092",
                "security_protocol": "SASL_SSL",
                "sasl_mechanism": "PLAIN",
                "sasl_username": "reader",
                "sasl_password": "secret",
                "dry_run": True,
            })

        start_events = [entry for entry in captured if entry[1] == "apache_kafka.connect.start"]
        self.assertTrue(start_events)
        self.assertEqual(start_events[0][2]["config"]["sasl_password"], "***")


if __name__ == "__main__":
    unittest.main()

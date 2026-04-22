import sys
import types
import unittest
from unittest.mock import patch

from connectors.integrations.rabbitmq.connector import RabbitMQConnector
from core.schema import validate_payload


class SimpleObject:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class FakeChannel:
    def __init__(self):
        self.queue_declare_calls = []
        self.exchange_declare_calls = []
        self.basic_get_calls = []
        self.basic_nack_calls = []
        self.basic_reject_calls = []
        self.queue_results = {}
        self.exchange_results = {}
        self.messages = {}

    def queue_declare(self, queue, passive=False):
        self.queue_declare_calls.append({"queue": queue, "passive": passive})
        result = self.queue_results.get(queue)
        if isinstance(result, Exception):
            raise result
        return result or SimpleObject(method=SimpleObject(message_count=0, consumer_count=0))

    def exchange_declare(self, exchange, exchange_type="direct", passive=False):
        self.exchange_declare_calls.append({"exchange": exchange, "exchange_type": exchange_type, "passive": passive})
        result = self.exchange_results.get(exchange)
        if isinstance(result, Exception):
            raise result
        return result or SimpleObject(method=SimpleObject())

    def basic_get(self, queue, auto_ack=True):
        self.basic_get_calls.append({"queue": queue, "auto_ack": auto_ack})
        items = self.messages.get(queue, [])
        if not items:
            return (None, None, None)
        return items.pop(0)

    def basic_nack(self, delivery_tag, multiple=False, requeue=True):
        self.basic_nack_calls.append({"delivery_tag": delivery_tag, "multiple": multiple, "requeue": requeue})

    def basic_reject(self, delivery_tag, requeue=True):
        self.basic_reject_calls.append({"delivery_tag": delivery_tag, "requeue": requeue})


class FakeConnection:
    instances = []

    def __init__(self, params):
        self.params = params
        self.channel_obj = FakeChannel()
        self.closed = False
        self.is_open = True
        FakeConnection.instances.append(self)

    def channel(self):
        return self.channel_obj

    def close(self):
        self.closed = True
        self.is_open = False


class FakePikaModule:
    class PlainCredentials:
        def __init__(self, username, password):
            self.username = username
            self.password = password

    class SSLOptions:
        def __init__(self, context, server_hostname):
            self.context = context
            self.server_hostname = server_hostname

    class ConnectionParameters:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    BlockingConnection = FakeConnection


class TestRabbitMQConnector(unittest.TestCase):
    def setUp(self):
        self.connector = RabbitMQConnector()
        FakeConnection.instances = []

    def _config(self, **extra):
        config = {
            "host": "rabbitmq.internal",
            "port": 5672,
            "username": "trim-reader",
            "password": "secret",
            "vhost": "/",
            "queue": "factory.events",
        }
        config.update(extra)
        return config

    def _patch_sdk(self):
        return patch.dict(sys.modules, {"pika": FakePikaModule()})

    def test_connect_dry_run(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_connect_mode, "dry_run")
        self.assertEqual(self.connector._last_connect_details["connect_check"], "queue")

    def test_connect_live_queue_check(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                ok = self.connector.connect(self._config())

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        conn = FakeConnection.instances[0]
        self.assertEqual(conn.params.kwargs["host"], "rabbitmq.internal")
        self.assertEqual(conn.channel_obj.queue_declare_calls[0]["queue"], "factory.events")
        self.assertEqual(self.connector._last_connect_details["message_count"], 0)

    def test_connect_management_overview_requires_api(self):
        ok = self.connector.connect(self._config(connect_check="management_overview", enable_management_api=False))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_read_get_returns_ok(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config()))
        channel = FakeConnection.instances[0].channel_obj
        channel.messages["factory.events"] = [
            (
                SimpleObject(delivery_tag=7, exchange="factory.direct", routing_key="factory.events", redelivered=False, message_count=0),
                SimpleObject(content_type="application/json", content_encoding=None, correlation_id="c1", reply_to=None, message_id="m1", timestamp=1713571200, headers={"source": "plc"}),
                b'{"value":1}',
            )
        ]

        payload = self.connector.read({"mode": "get", "queue": "factory.events", "max_messages": 1})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        record = payload["data"]["records"][0]
        self.assertEqual(record["body_encoding"], "json")
        self.assertEqual(record["body"]["value"], 1)
        self.assertEqual(record["headers"]["source"], "plc")

    def test_read_get_returns_partial_when_under_requested_max(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config()))
        channel = FakeConnection.instances[0].channel_obj
        channel.messages["factory.events"] = [
            (
                SimpleObject(delivery_tag=7, exchange="factory.direct", routing_key="factory.events", redelivered=False, message_count=0),
                SimpleObject(content_type="text/plain", content_encoding=None, correlation_id=None, reply_to=None, message_id="m1", timestamp=1713571200, headers={}),
                b"hello",
            )
        ]

        payload = self.connector.read({"mode": "get", "queue": "factory.events", "max_messages": 2})
        self.assertEqual(payload["status"], "partial")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["received_messages"], 1)

    def test_read_get_nacks_sampled_messages_when_auto_ack_disabled(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config()))
        channel = FakeConnection.instances[0].channel_obj
        channel.messages["factory.events"] = [
            (
                SimpleObject(delivery_tag=11, exchange="factory.direct", routing_key="factory.events", redelivered=False, message_count=0),
                SimpleObject(content_type="text/plain", content_encoding=None, correlation_id=None, reply_to=None, message_id="m2", timestamp=1713571200, headers={}),
                b"hello",
            )
        ]

        payload = self.connector.read({"mode": "get", "queue": "factory.events", "max_messages": 1, "auto_ack": False, "requeue_on_nack": True})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(channel.basic_nack_calls[0]["delivery_tag"], 11)
        self.assertTrue(channel.basic_nack_calls[0]["requeue"])
        self.assertEqual(payload["data"]["metadata"]["message_release_actions"][0]["action"], "nack")

    def test_read_queue_mode(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config()))
        payload = self.connector.read({"mode": "queue", "queue": "factory.events"})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["entity_type"], "queue")

    def test_discover_uses_management_api_when_enabled(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config(enable_management_api=True, management_password="mgmt-secret")))
        responses = {
            "/api/queues/%2F?page=1&page_size=100&disable_stats=true": [
                {"name": "factory.events", "vhost": "/", "durable": True, "auto_delete": False, "exclusive": False, "arguments": {}}
            ],
            "/api/exchanges/%2F?page=1&page_size=100&disable_stats=true": [
                {"name": "factory.direct", "vhost": "/", "type": "direct", "durable": True, "auto_delete": False, "internal": False, "arguments": {}}
            ],
            "/api/bindings/%2F?page=1&page_size=100": [
                {"source": "factory.direct", "vhost": "/", "destination": "factory.events", "destination_type": "queue", "routing_key": "factory.events", "arguments": {}}
            ],
        }

        with patch.object(self.connector, "_management_get", side_effect=lambda path: responses[path]):
            discovered = self.connector.discover()

        entity_types = {item["entity_type"] for item in discovered}
        self.assertIn("queue", entity_types)
        self.assertIn("exchange", entity_types)
        self.assertIn("binding", entity_types)

    def test_test_includes_management_overview(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config(enable_management_api=True, management_password="mgmt-secret")))
        with patch.object(self.connector, "_management_get", return_value={"cluster_name": "rabbit@node1", "rabbitmq_version": "4.1.0", "queue_totals": {"messages": 5}, "object_totals": {"queues": 1}}):
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        tests = [item["test"] for item in payload["data"]["records"]]
        self.assertIn("management_overview", tests)

    def test_connect_redacts_passwords_in_logs(self):
        captured = []

        def fake_log(level, event, **context):
            captured.append((level, event, context))

        with patch("connectors.integrations.rabbitmq.connector.log_event", side_effect=fake_log):
            self.connector.connect(self._config(dry_run=True, management_password="mgmt-secret"))

        start_events = [entry for entry in captured if entry[1] == "rabbitmq.connect.start"]
        self.assertTrue(start_events)
        config = start_events[0][2]["config"]
        self.assertEqual(config["password"], "***")
        self.assertEqual(config["management_password"], "***")

    def test_disconnect_closes_connection(self):
        with self._patch_sdk():
            with patch.object(self.connector, "_tcp_preflight", return_value=None):
                self.assertTrue(self.connector.connect(self._config()))
        conn = FakeConnection.instances[0]
        self.connector.disconnect()
        self.assertTrue(conn.closed)
        self.assertFalse(self.connector.connected)


if __name__ == "__main__":
    unittest.main()

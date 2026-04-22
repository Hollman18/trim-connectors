import sys
import types
import unittest
from unittest.mock import patch

from connectors.ot.mqtt.connector import MQTTConnector
from core.schema import validate_payload


class FakeEvent:
    def __init__(self, ready=True):
        self.ready = ready
        self.cleared = False

    def wait(self, timeout=None):
        return self.ready

    def clear(self):
        self.cleared = True

    def set(self):
        self.ready = True


class FakeMessage:
    def __init__(self, payload=b"", topic="factory/demo", qos=0, retain=False, dup=False, mid=1):
        self.payload = payload
        self.topic = topic
        self.qos = qos
        self.retain = retain
        self.dup = dup
        self.mid = mid


class FakeClient:
    def __init__(self):
        self.subscribe_calls = []
        self.unsubscribe_calls = []
        self.loop_started = False
        self.loop_stopped = False
        self.disconnected = False
        self.username = None
        self.password = None
        self.tls_kwargs = None
        self.tls_insecure = None
        self.reconnect_delay = None
        self.max_inflight = None
        self.max_queued = None
        self.ws_path = None
        self.connect_calls = []
        self.on_connect = None
        self.on_disconnect = None
        self.on_subscribe = None
        self.on_message = None

    def enable_logger(self):
        return None

    def reconnect_delay_set(self, min_delay, max_delay):
        self.reconnect_delay = (min_delay, max_delay)

    def max_inflight_messages_set(self, value):
        self.max_inflight = value

    def max_queued_messages_set(self, value):
        self.max_queued = value

    def username_pw_set(self, username, password):
        self.username = username
        self.password = password

    def tls_set(self, **kwargs):
        self.tls_kwargs = kwargs

    def tls_insecure_set(self, value):
        self.tls_insecure = value

    def ws_set_options(self, path=None):
        self.ws_path = path

    def connect(self, host, port, keepalive):
        self.connect_calls.append((host, port, keepalive))
        if self.on_connect is not None:
            self.on_connect(self, None, None, 0)
        return 0

    def loop_start(self):
        self.loop_started = True

    def loop_stop(self):
        self.loop_stopped = True

    def disconnect(self):
        self.disconnected = True

    def subscribe(self, topics):
        self.subscribe_calls.append(topics)
        return (0, 1)

    def unsubscribe(self, topics):
        self.unsubscribe_calls.append(topics)
        return (0, 1)


class FakeMQTTModule:
    MQTTv31 = 3
    MQTTv311 = 4
    MQTTv5 = 5
    CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)

    def __init__(self, client):
        self._client = client

    def Client(self, **kwargs):
        self.client_kwargs = kwargs
        return self._client


class TestMQTTConnector(unittest.TestCase):
    def setUp(self):
        self.connector = MQTTConnector()

    def _config(self, **extra):
        config = {
            "host": "broker.internal",
            "port": 8883,
            "username": "trim-reader",
            "password": "secret",
            "tls": True,
            "ca_certs": "/etc/ssl/certs/ca-certificates.crt",
            "client_id": "trim-edge-01",
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_connect_mode, "dry_run")
        self.assertEqual(self.connector._last_source["host"], "broker.internal")

    def test_connect_rejects_invalid_transport(self):
        ok = self.connector.connect(self._config(transport="udp"))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_username_without_password(self):
        ok = self.connector.connect(self._config(password=""))
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_invalid_topic_wildcard_shape(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"topic": "factory/#/state", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_decode_payload_json_mode_invalid_payload_is_structured_error(self):
        with self.assertRaisesRegex(Exception, "valid UTF-8 JSON payload"):
            self.connector._decode_payload(b"not-json", mode="json")

    def test_read_dry_run_auto_payload(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"topic": "factory/line1/state", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["payload_type"], "json")
        self.assertEqual(payload["data"]["metadata"]["requested_max_messages"], 1)
        self.assertEqual(payload["data"]["metadata"]["received_messages"], 1)
        self.assertTrue(payload["data"]["metadata"]["include_retained"])
        self.assertEqual(payload["data"]["metadata"]["retained_skipped_messages"], 0)

    def test_read_dry_run_respects_json_filters(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "topic": "factory/line1/state",
            "dry_run": True,
            "json_field_equals": {"unit": "demo"},
            "json_required_keys": ["value"],
            "payload_contains": "demo",
        })
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(len(payload["data"]["records"]), 1)
        self.assertEqual(payload["data"]["metadata"]["filtered_out_messages"], 0)
        validate_payload(payload)

    def test_read_filters_retained_and_returns_partial_when_under_target(self):
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector._drain_messages = lambda: None
        self.connector.source(host="broker.internal", source_type="broker", vendor="generic")
        self.connector._message_queue.put(FakeMessage(payload=b'{"value": 1}', topic="factory/r1", retain=True))
        self.connector._message_queue.put(FakeMessage(payload=b'{"value": 2}', topic="factory/r1", retain=False, qos=1, mid=2))

        payload = self.connector.read({
            "topic": "factory/r1",
            "max_messages": 2,
            "read_timeout_seconds": 0.01,
            "include_retained": False,
        })

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["data"]["metadata"]["received_messages"], 1)
        self.assertEqual(payload["data"]["metadata"]["retained_skipped_messages"], 1)
        self.assertEqual(payload["data"]["records"][0]["payload"]["value"], 2)
        self.assertEqual(self.connector.client.unsubscribe_calls[-1], ["factory/r1"])
        validate_payload(payload)

    def test_read_filters_topic_and_payload_after_subscription(self):
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector._drain_messages = lambda: None
        self.connector.source(host="broker.internal", source_type="broker", vendor="generic")
        self.connector._message_queue.put(FakeMessage(payload=b'{"device":{"status":"idle"}}', topic="factory/line1/telemetry"))
        self.connector._message_queue.put(FakeMessage(payload=b'{"device":{"status":"running"}}', topic="factory/line1/ignore"))
        self.connector._message_queue.put(FakeMessage(payload=b'{"device":{"status":"running"},"line":"line1"}', topic="factory/line1/telemetry", qos=1, mid=7))

        payload = self.connector.read({
            "topic": "factory/line1/#",
            "max_messages": 1,
            "read_timeout_seconds": 0.01,
            "topic_regex": "^factory/line1/telemetry$",
            "payload_contains": "line1",
            "json_required_keys": ["device.status"],
            "json_field_equals": {"device.status": "running"},
        })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["filtered_out_messages"], 2)
        self.assertEqual(payload["data"]["records"][0]["topic"], "factory/line1/telemetry")
        self.assertEqual(payload["data"]["records"][0]["payload"]["device"]["status"], "running")
        validate_payload(payload)

    def test_read_returns_subscribe_error(self):
        self.connector.connected = True
        client = FakeClient()
        client.subscribe = lambda topics: (1, None)
        self.connector.client = client
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector.source(host="broker.internal", source_type="broker", vendor="generic")

        payload = self.connector.read({"topic": "factory/r1", "read_timeout_seconds": 0.01})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_read_rejects_invalid_filter_regex(self):
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector.source(host="broker.internal", source_type="broker", vendor="generic")

        payload = self.connector.read({"topic": "factory/r1", "topic_regex": "["})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_honors_topic_exclude_regex(self):
        self.connector.connected = True
        self.connector.client = FakeClient()
        self.connector._subscribe_event = FakeEvent(ready=True)
        self.connector._drain_messages = lambda: None
        self.connector.source(host="broker.internal", source_type="broker", vendor="generic")
        self.connector._message_queue.put(FakeMessage(payload=b'{"value": 2}', topic="factory/exclude"))
        self.connector._message_queue.put(FakeMessage(payload=b'{"value": 1}', topic="factory/include"))

        payload = self.connector.read({
            "topic": "factory/#",
            "max_messages": 1,
            "read_timeout_seconds": 0.01,
            "topic_exclude_regex": "exclude$",
        })

        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["topic"], "factory/include")
        self.assertEqual(payload["data"]["metadata"]["filtered_out_messages"], 1)

    def test_decode_payload_rejects_invalid_preview_limit(self):
        with self.assertRaisesRegex(Exception, "payload_preview_bytes must be between 1 and"):
            self.connector._decode_payload(b"abc", max_preview_bytes=0)

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"topic": "factory/r1"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")

    def test_connect_live_builds_secure_client_and_redacts_password_in_logs(self):
        fake_client = FakeClient()
        fake_mqtt = FakeMQTTModule(fake_client)
        captured_logs = []

        def fake_log(level, event, **context):
            captured_logs.append((level, event, context))

        with patch.dict(sys.modules, {"paho": types.ModuleType("paho"), "paho.mqtt": types.ModuleType("paho.mqtt"), "paho.mqtt.client": fake_mqtt}):
            with patch("connectors.ot.mqtt.connector.log_event", side_effect=fake_log):
                with patch.object(self.connector, "_tcp_preflight", return_value=None):
                    with patch.object(self.connector, "with_retry", side_effect=lambda fn: (fn(), {"attempts": 1})):
                        self.connector._reset_runtime_state()
                        self.connector._connect_event = FakeEvent(ready=True)
                        ok = self.connector.connect(self._config())

        self.assertTrue(ok)
        self.assertTrue(fake_client.loop_started)
        self.assertEqual(fake_client.username, "trim-reader")
        self.assertEqual(fake_client.password, "secret")
        self.assertTrue(fake_client.tls_kwargs)
        start_logs = [entry for entry in captured_logs if entry[1] == "mqtt_connect_start"]
        self.assertTrue(start_logs)
        self.assertEqual(start_logs[0][2]["config"]["password"], "***")

    def test_subscribe_reason_code_qos1_is_not_rejected(self):
        payload = self.connector._reason_code_to_payload(1)
        self.assertFalse(self.connector._is_subscribe_failure(payload))
        payload = self.connector._reason_code_to_payload(128)
        self.assertTrue(self.connector._is_subscribe_failure(payload))

    def test_test_exposes_runtime_preflight_metadata(self):
        self.connector.connect(self._config(dry_run=True, transport="websockets", websocket_path="/mqtt"))
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["scope"], "connectivity_only")
        self.assertEqual(payload["data"]["metadata"]["preflight"]["transport"], "websockets")
        self.assertEqual(payload["data"]["metadata"]["preflight"]["websocket_path"], "/mqtt")
        self.assertIn("payload_mode", payload["data"]["metadata"]["supported_query_fields"])

    def test_discover_returns_runtime_preflight_shape(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.discover()
        self.assertEqual(payload[0]["mode"], "dry_run")
        self.assertEqual(payload[0]["scope"], "runtime_preflight")
        self.assertFalse(payload[0]["supports_live_catalog"])
        self.assertIn("topic", payload[0]["supported_query_fields"])

    def test_disconnect_stops_loop(self):
        client = FakeClient()
        self.connector.client = client
        self.connector.connected = True
        self.connector._loop_started = True
        self.connector.disconnect()
        self.assertTrue(client.disconnected)
        self.assertTrue(client.loop_stopped)
        self.assertFalse(self.connector.connected)


if __name__ == "__main__":
    unittest.main()

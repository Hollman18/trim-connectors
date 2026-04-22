import types
import unittest
from unittest.mock import patch

from connectors.databases.redis.connector import RedisConnector
from core.schema import validate_payload


class FakeRedisClient:
    def __init__(self):
        self.calls = []
        self._scan_responses = []
        self._type_map = {}
        self._xread_response = []
        self._xrange_response = []
        self._xrevrange_response = []
        self._xinfo_stream_map = {}
        self._xinfo_groups_map = {}
        self._xinfo_consumers_map = {}
        self._ping = True
        self._info = {
            "redis_version": "7.2.0",
            "redis_mode": "standalone",
            "process_id": 123,
            "tcp_port": 6379,
        }

    def ping(self):
        self.calls.append(("ping",))
        return self._ping

    def info(self, section=None):
        self.calls.append(("info", section))
        return dict(self._info)

    def xread(self, streams=None, count=None, block=None):
        self.calls.append(("xread", streams, count, block))
        return list(self._xread_response)

    def xrange(self, stream, min=None, max=None, count=None):
        self.calls.append(("xrange", stream, min, max, count))
        return list(self._xrange_response)

    def xrevrange(self, stream, max=None, min=None, count=None):
        self.calls.append(("xrevrange", stream, max, min, count))
        return list(self._xrevrange_response)

    def xinfo_stream(self, stream, full=False, count=None):
        self.calls.append(("xinfo_stream", stream, full, count))
        return dict(self._xinfo_stream_map[stream])

    def xinfo_groups(self, stream):
        self.calls.append(("xinfo_groups", stream))
        return list(self._xinfo_groups_map.get(stream, []))

    def xinfo_consumers(self, stream, group):
        self.calls.append(("xinfo_consumers", stream, group))
        return list(self._xinfo_consumers_map.get((stream, group), []))

    def scan(self, cursor=0, match=None, count=None):
        self.calls.append(("scan", cursor, match, count))
        if self._scan_responses:
            return self._scan_responses.pop(0)
        return 0, []

    def type(self, key):
        self.calls.append(("type", key))
        return self._type_map.get(key, "none")


class FakeRedisFactory:
    def __init__(self, client):
        self.client = client
        self.calls = []
        self.from_url_calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.client

    def from_url(self, url, **kwargs):
        self.from_url_calls.append((url, kwargs))
        return self.client


class TestRedisConnector(unittest.TestCase):
    def setUp(self):
        self.connector = RedisConnector()

    def _config(self, **extra):
        config = {
            "host": "redis.internal",
            "port": 6379,
        }
        config.update(extra)
        return config

    def test_connect_dry_run(self):
        with patch("importlib.import_module", side_effect=AssertionError("driver import should not happen in dry_run")):
            ok = self.connector.connect(self._config(dry_run=True))
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._last_source["vendor"], "redis")
        self.assertEqual(self.connector._last_source["mode"], "streams")

    def test_connect_uses_redis_driver(self):
        client = FakeRedisClient()
        factory = FakeRedisFactory(client)
        fake_module = types.SimpleNamespace(Redis=factory)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect(self._config(username="trim_reader", password="secret", ssl=True, ssl_ca_certs="/tmp/ca.pem"))

        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector._driver_name, "redis")
        self.assertEqual(factory.calls[0]["host"], "redis.internal")
        self.assertEqual(factory.calls[0]["port"], 6379)
        self.assertEqual(factory.calls[0]["username"], "trim_reader")
        self.assertTrue(factory.calls[0]["ssl"])

    def test_connect_uses_from_url_when_url_present(self):
        client = FakeRedisClient()
        factory = FakeRedisFactory(client)
        fake_module = types.SimpleNamespace(Redis=factory)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({"url": "redis://redis.internal:6379/0"})

        self.assertTrue(ok)
        self.assertEqual(factory.from_url_calls[0][0], "redis://redis.internal:6379/0")
        self.assertEqual(self.connector._last_source["host"], "redis.internal")
        self.assertEqual(self.connector._last_source["transport"], "url")
        self.assertEqual(self.connector._last_source["db"], 0)

    def test_connect_redacts_credentials_from_url_source_metadata(self):
        client = FakeRedisClient()
        factory = FakeRedisFactory(client)
        fake_module = types.SimpleNamespace(Redis=factory)

        with patch("importlib.import_module", return_value=fake_module):
            ok = self.connector.connect({"url": "rediss://trim_reader:secret@redis.internal:6380/5"})

        self.assertTrue(ok)
        self.assertEqual(self.connector._last_source["host"], "redis.internal")
        self.assertEqual(self.connector._last_source["port"], 6380)
        self.assertEqual(self.connector._last_source["db"], 5)
        self.assertTrue(self.connector._last_source["ssl"])
        self.assertEqual(self.connector._last_source["transport"], "url")

    def test_connect_rejects_host_plus_url(self):
        ok = self.connector.connect({"host": "redis.internal", "url": "redis://redis.internal:6379/0"})
        self.assertFalse(ok)

    def test_connect_rejects_half_tls_pair(self):
        self.assertFalse(self.connector.connect(self._config(ssl=True, ssl_certfile="/tmp/client.crt")))
        self.assertFalse(self.connector.connect(self._config(ssl=True, ssl_keyfile="/tmp/client.key")))

    def test_read_xread_dry_run(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "mode": "xread",
            "streams": ["streams:line1", "streams:line2"],
            "last_ids": ["0-0", "$"],
            "count": 25,
            "block_ms": 10,
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        preview = payload["data"]["records"][0]["preview"]
        self.assertEqual(preview["operation"], "xread")
        self.assertEqual(preview["streams"]["streams:line1"], "0-0")

    def test_read_rejects_invalid_mode(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({"mode": "delete_everything", "dry_run": True})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_requires_matching_last_ids_length(self):
        self.connector.connect(self._config(dry_run=True))
        payload = self.connector.read({
            "mode": "xread",
            "streams": ["streams:line1", "streams:line2"],
            "last_ids": ["0-0"],
            "dry_run": True,
        })
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_xread_executes_and_normalizes_entries(self):
        client = FakeRedisClient()
        client._xread_response = [
            ("streams:line1", [("1710000000000-0", {"temp": "22.3", "state": "run"})]),
            ("streams:line2", [("1710000001000-0", {"temp": "24.1"})]),
        ]
        self.connector.client = client
        self.connector.connected = True
        self.connector.source(host="redis.internal", source_type="database", vendor="redis")

        payload = self.connector.read({
            "mode": "xread",
            "streams": ["streams:line1", "streams:line2"],
            "last_ids": ["0-0", "0-0"],
            "count": 10,
        })

        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["metadata"]["row_count"], 2)
        self.assertEqual(payload["data"]["records"][0]["stream"], "streams:line1")
        self.assertEqual(payload["data"]["records"][0]["fields"]["temp"], "22.3")

    def test_read_xrange_executes(self):
        client = FakeRedisClient()
        client._xrange_response = [
            ("1710000000000-0", {"temp": "22.3"}),
            ("1710000001000-0", {"temp": "22.7"}),
        ]
        self.connector.client = client
        self.connector.connected = True
        self.connector.source(host="redis.internal", source_type="database", vendor="redis")

        payload = self.connector.read({
            "mode": "xrange",
            "stream": "streams:line1",
            "start": "-",
            "end": "+",
            "count": 2,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][1]["id"], "1710000001000-0")

    def test_read_xinfo_stream_full(self):
        client = FakeRedisClient()
        client._xinfo_stream_map["streams:line1"] = {
            "length": 12,
            "radix-tree-keys": 1,
            "groups": 2,
            "last-generated-id": "1710000001000-0",
        }
        self.connector.client = client
        self.connector.connected = True
        self.connector.source(host="redis.internal", source_type="database", vendor="redis")

        payload = self.connector.read({
            "mode": "xinfo_stream",
            "stream": "streams:line1",
            "full": True,
            "count": 50,
        })
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        self.assertEqual(payload["data"]["records"][0]["stream"], "streams:line1")
        self.assertTrue(any(call[0] == "xinfo_stream" and call[2] is True for call in client.calls))

    def test_read_xinfo_groups_and_consumers(self):
        client = FakeRedisClient()
        client._xinfo_groups_map["streams:line1"] = [{"name": "trim-readers", "consumers": 2, "pending": 0}]
        client._xinfo_consumers_map[("streams:line1", "trim-readers")] = [{"name": "worker-1", "pending": 0, "idle": 10}]
        self.connector.client = client
        self.connector.connected = True
        self.connector.source(host="redis.internal", source_type="database", vendor="redis")

        groups_payload = self.connector.read({"mode": "xinfo_groups", "stream": "streams:line1"})
        consumers_payload = self.connector.read({"mode": "xinfo_consumers", "stream": "streams:line1", "group": "trim-readers"})

        self.assertEqual(groups_payload["status"], "ok")
        self.assertEqual(consumers_payload["status"], "ok")
        self.assertEqual(groups_payload["data"]["records"][0]["name"], "trim-readers")
        self.assertEqual(consumers_payload["data"]["records"][0]["group"], "trim-readers")

    def test_read_returns_not_connected(self):
        payload = self.connector.read({"mode": "xread", "streams": ["streams:line1"], "last_ids": ["0-0"]})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "not_connected")

    def test_test_returns_server_info(self):
        client = FakeRedisClient()
        self.connector.client = client
        self.connector.connected = True
        self.connector.source(host="redis.internal", source_type="database", vendor="redis")

        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        validate_payload(payload)
        record = payload["data"]["records"][0]
        self.assertTrue(record["ping"])
        self.assertEqual(record["redis_mode"], "standalone")

    def test_discover_returns_hint_when_not_connected(self):
        items = self.connector.discover()
        self.assertEqual(items[0]["type"], "stream_discovery")

    def test_discover_filters_stream_keys_and_enriches_metadata(self):
        client = FakeRedisClient()
        client._scan_responses = [
            (1, ["streams:line1", "cache:key"]),
            (0, ["streams:line2"]),
        ]
        client._type_map = {
            "streams:line1": "stream",
            "cache:key": "string",
            "streams:line2": "stream",
        }
        client._xinfo_stream_map = {
            "streams:line1": {
                "length": 10,
                "radix-tree-keys": 1,
                "radix-tree-nodes": 2,
                "last-generated-id": "1710000001000-0",
                "entries-added": 10,
                "first-entry": ["1710000000000-0", {"temp": "22.3"}],
                "last-entry": ["1710000001000-0", {"temp": "22.7"}],
            },
            "streams:line2": {
                "length": 5,
                "radix-tree-keys": 1,
                "radix-tree-nodes": 1,
                "last-generated-id": "1710000002000-0",
                "entries-added": 5,
                "first-entry": ["1710000000500-0", {"temp": "24.0"}],
                "last-entry": ["1710000002000-0", {"temp": "24.5"}],
            },
        }
        client._xinfo_groups_map = {
            "streams:line1": [{"name": "trim-readers", "consumers": 2, "pending": 0}],
            "streams:line2": [],
        }
        self.connector.client = client
        self.connector.connected = True
        self.connector._connect_config = {"stream_patterns": ["streams:*"], "discover_count": 100, "discover_max_streams": 10}

        items = self.connector.discover()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["stream"], "streams:line1")
        self.assertEqual(items[0]["groups"][0]["name"], "trim-readers")
        self.assertEqual(items[0]["group_count"], 1)
        self.assertEqual(items[0]["consumer_count"], 2)
        self.assertEqual(items[0]["first_entry"]["stream"], "streams:line1")
        self.assertEqual(items[0]["last_entry"]["id"], "1710000001000-0")
        self.assertEqual(items[1]["length"], 5)


if __name__ == "__main__":
    unittest.main()

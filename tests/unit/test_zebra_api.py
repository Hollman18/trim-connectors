import unittest
from unittest.mock import patch

from connectors.iot.zebra_api.connector import ZebraApiConnector
from core.schema import validate_payload


class FakeSocket:
    def __init__(self, responses=None, recv_timeout_after_data=False, connect_error=None):
        self.responses = [
            item if isinstance(item, bytes) else str(item).encode("utf-8") for item in (responses or [])
        ]
        self.recv_timeout_after_data = recv_timeout_after_data
        self.connect_error = connect_error
        self.sent = []
        self.timeout = None
        self.closed = False

    def settimeout(self, value):
        self.timeout = value

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, _size):
        if self.responses:
            return self.responses.pop(0)
        if self.recv_timeout_after_data:
            raise TimeoutError("timed out")
        return b""

    def close(self):
        self.closed = True

    def __enter__(self):
        if self.connect_error:
            raise self.connect_error
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class TestZebraApiConnector(unittest.TestCase):
    def setUp(self):
        self.connector = ZebraApiConnector()

    def test_connect_dry_run_accepts_endpoint(self):
        ok = self.connector.connect({"endpoint": "tcp://zebra-printer.local:9100", "dry_run": True})
        self.assertTrue(ok)
        self.assertEqual(self.connector.config["host"], "zebra-printer.local")
        self.assertEqual(self.connector.config["port"], 9100)

    def test_connect_live_runs_preflight_getvar(self):
        fake_socket = FakeSocket(responses=[b'"ZT411"\r\n'])
        with patch("connectors.iot.zebra_api.connector.socket.create_connection", return_value=fake_socket):
            ok = self.connector.connect({"host": "10.0.0.50", "preflight_vars": ["apl.name"]})
        self.assertTrue(ok)
        self.assertIn(b'! U1 getvar "apl.name"\r\n', fake_socket.sent)

    def test_test_dry_run_returns_configured(self):
        self.connector.connect({"host": "10.0.0.50", "dry_run": True})
        payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["test"], "configured")
        validate_payload(payload)

    def test_read_getvar_strips_quotes(self):
        sockets = [
            FakeSocket(responses=[b'"ABC123"\r\n']),
            FakeSocket(responses=[b'"ABC123"\r\n']),
        ]
        with patch("connectors.iot.zebra_api.connector.socket.create_connection", side_effect=sockets):
            self.connector.connect({"host": "10.0.0.50", "preflight_vars": ["device.unique_id"]})
            payload = self.connector.read({"operation": "getvar", "setting": "device.unique_id"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["value"], "ABC123")
        validate_payload(payload)

    def test_read_getvars_can_return_partial(self):
        sockets = [
            FakeSocket(responses=[b'"ABC123"\r\n']),
            FakeSocket(responses=[b'"ABC123"\r\n']),
            FakeSocket(responses=[b'ERROR\r\n']),
        ]
        with patch("connectors.iot.zebra_api.connector.socket.create_connection", side_effect=sockets):
            self.connector.connect({"host": "10.0.0.50", "preflight_vars": ["device.unique_id"]})
            payload = self.connector.read({"operation": "getvars", "settings": ["device.unique_id", "bad.var"]})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["data"]["records"][0]["setting"], "device.unique_id")
        self.assertEqual(payload["error"]["code"], "partial_read")

    def test_read_do_rejects_non_whitelisted_command(self):
        self.connector.connect({"host": "10.0.0.50", "dry_run": True})
        payload = self.connector.read({"operation": "do", "setting": "device.reset"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_do_file_dir_parses_entries(self):
        sockets = [
            FakeSocket(responses=[b'"ZT411"\r\n']),
            FakeSocket(responses=[b'4096 TEST.ZPL\r\n2048 IMAGE.GRF\r\n']),
        ]
        with patch("connectors.iot.zebra_api.connector.socket.create_connection", side_effect=sockets):
            self.connector.connect({"host": "10.0.0.50", "preflight_vars": ["apl.name"]})
            payload = self.connector.read({"operation": "do", "setting": "file.dir", "value": "E:"})
        self.assertEqual(payload["status"], "ok")
        entries = payload["data"]["records"][0]["entries"]
        self.assertEqual(entries[0]["name"], "TEST.ZPL")
        self.assertEqual(entries[0]["size"], 4096)

    def test_read_raw_command_can_be_disabled(self):
        self.connector.connect({"host": "10.0.0.50", "dry_run": True, "allow_raw_command": False})
        payload = self.connector.read({"operation": "raw_command", "command": '! U1 getvar "apl.name"'})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_read_raw_command_blocks_multiline_by_default(self):
        self.connector.connect({"host": "10.0.0.50", "dry_run": True})
        payload = self.connector.read({"operation": "raw_command", "command": '! U1 getvar "apl.name"\n! U1 getvar "ip.addr"'})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "config_error")

    def test_profiles_are_applied(self):
        self.connector.connect({
            "host": "10.0.0.50",
            "dry_run": True,
            "profiles": {
                "printer_identity": {"operation": "getvar", "setting": "device.unique_id"}
            },
        })
        payload = self.connector.read({"profile": "printer_identity", "dry_run": True})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["profile"], "printer_identity")
        self.assertEqual(payload["data"]["metadata"]["query_trace"]["setting"], "device.unique_id")

    def test_discover_collects_identity_network_status_and_file_dir(self):
        sockets = [
            FakeSocket(responses=[b'"ZT411"\r\n']),
            FakeSocket(responses=[b'"12345"\r\n']),
            FakeSocket(responses=[b'"ZT411"\r\n']),
            FakeSocket(responses=[b'"Line 1"\r\n']),
            FakeSocket(responses=[b'"10.0.0.50"\r\n']),
            FakeSocket(responses=[b'"255.255.255.0"\r\n']),
            FakeSocket(responses=[b'"AC"\r\n']),
            FakeSocket(responses=[b'4096 TEST.ZPL\r\n']),
        ]
        with patch("connectors.iot.zebra_api.connector.socket.create_connection", side_effect=sockets):
            self.connector.connect({
                "host": "10.0.0.50",
                "preflight_vars": ["apl.name"],
                "discover_identity_vars": ["device.unique_id", "apl.name", "device.friendly_name"],
                "discover_network_vars": ["ip.addr", "ip.netmask"],
                "discover_status_vars": ["power.source"],
                "discover_file_dir_args": ["E:"],
            })
            items = self.connector.discover()
        self.assertEqual(items[1]["type"], "identity")
        self.assertEqual(items[2]["type"], "network")
        self.assertEqual(items[3]["type"], "status")
        self.assertEqual(items[4]["type"], "file_dir")
        self.assertEqual(items[4]["records"][0]["entries"][0]["name"], "TEST.ZPL")

    def test_connect_timeout_maps_to_failure(self):
        with patch("connectors.iot.zebra_api.connector.socket.create_connection", side_effect=TimeoutError("timed out")):
            ok = self.connector.connect({"host": "10.0.0.50", "preflight_vars": ["apl.name"]})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()

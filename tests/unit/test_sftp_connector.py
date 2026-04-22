import io
import stat
import unittest
from unittest.mock import patch

from connectors.integrations.sftp.connector import SFTPConnector
from core.schema import validate_payload


class FakeStat:
    def __init__(self, st_mode, st_size=0, st_mtime=1710000000, st_atime=1710000000, st_uid=1000, st_gid=1000, filename=None):
        self.st_mode = st_mode
        self.st_size = st_size
        self.st_mtime = st_mtime
        self.st_atime = st_atime
        self.st_uid = st_uid
        self.st_gid = st_gid
        self.filename = filename


class FakeFile(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


class FakeSFTPClient:
    def __init__(self):
        self.files = {
            "/incoming/data.csv": b"a,b\n1,2\n",
            "/incoming/blob.bin": b"\x00\x01\x02\x03",
        }
        self.stats = {
            "/": FakeStat(stat.S_IFDIR | 0o755),
            "/incoming": FakeStat(stat.S_IFDIR | 0o755),
            "/incoming/data.csv": FakeStat(stat.S_IFREG | 0o644, st_size=8),
            "/incoming/blob.bin": FakeStat(stat.S_IFREG | 0o644, st_size=4),
        }
        self.closed = False

    def normalize(self, path):
        return "/srv/chroot"

    def listdir_attr(self, path):
        if path == "/incoming":
            return [
                FakeStat(stat.S_IFREG | 0o644, st_size=8, filename="data.csv"),
                FakeStat(stat.S_IFREG | 0o644, st_size=4, filename="blob.bin"),
            ]
        if path == "/":
            return [FakeStat(stat.S_IFDIR | 0o755, filename="incoming")]
        raise FileNotFoundError(path)

    def lstat(self, path):
        if path in self.stats:
            return self.stats[path]
        raise FileNotFoundError(path)

    def stat(self, path):
        return self.lstat(path)

    def file(self, path, mode):
        if path not in self.files:
            raise FileNotFoundError(path)
        return FakeFile(self.files[path])

    def close(self):
        self.closed = True


class FakeSSHClient:
    def __init__(self):
        self.loaded_system = False
        self.loaded_host_keys = []
        self.policy = None
        self.connect_calls = []
        self.closed = False
        self.sftp = FakeSFTPClient()

    def load_system_host_keys(self):
        self.loaded_system = True

    def load_host_keys(self, path):
        self.loaded_host_keys.append(path)

    def set_missing_host_key_policy(self, policy):
        self.policy = policy

    def connect(self, **kwargs):
        self.connect_calls.append(kwargs)
        if kwargs.get("password") == "bad":
            raise FakeAuthenticationException("bad credentials")

    def open_sftp(self):
        return self.sftp

    def close(self):
        self.closed = True


class FakeAuthenticationException(Exception):
    pass


class FakeSSHException(Exception):
    pass


class FakePolicy:
    pass


class FakeParamikoModule:
    class AutoAddPolicy(FakePolicy):
        pass

    class WarningPolicy(FakePolicy):
        pass

    class RejectPolicy(FakePolicy):
        pass

    AuthenticationException = FakeAuthenticationException
    SSHException = FakeSSHException

    def __init__(self):
        self.last_client = None

    def SSHClient(self):
        self.last_client = FakeSSHClient()
        return self.last_client


class TestSFTPConnector(unittest.TestCase):
    def setUp(self):
        self.connector = SFTPConnector()

    def test_connect_dry_run_ok(self):
        ok = self.connector.connect({
            "host": "sftp.local",
            "username": "demo",
            "password": "secret",
            "dry_run": True,
        })
        self.assertTrue(ok)
        self.assertTrue(self.connector.connected)
        self.assertEqual(self.connector.config["auth_mode"], "password")

    def test_connect_live_password_uses_paramiko(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            ok = self.connector.connect({
                "host": "sftp.local",
                "port": 2222,
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
                "known_hosts_path": "/tmp/known_hosts",
                "host_key_policy": "warning",
            })
        self.assertTrue(ok)
        self.assertEqual(fake_paramiko.last_client.connect_calls[0]["hostname"], "sftp.local")
        self.assertEqual(fake_paramiko.last_client.connect_calls[0]["port"], 2222)
        self.assertEqual(fake_paramiko.last_client.connect_calls[0]["password"], "secret")
        self.assertEqual(fake_paramiko.last_client.loaded_host_keys, ["/tmp/known_hosts"])
        self.assertEqual(fake_paramiko.last_client.policy.__class__.__name__, "WarningPolicy")

    def test_connect_maps_auth_failure(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            ok = self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "bad",
                "auth_mode": "password",
            })
        self.assertFalse(ok)
        self.assertFalse(self.connector.connected)

    def test_connect_rejects_private_key_without_username(self):
        ok = self.connector.connect({
            "host": "sftp.local",
            "auth_mode": "private_key",
            "private_key_path": "/tmp/id_rsa",
            "dry_run": True,
        })
        self.assertFalse(ok)

    def test_test_live_returns_connected(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
                "root_path": "/incoming",
            })
            payload = self.connector.test()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["type"], "directory")
        validate_payload(payload)

    def test_read_text_file(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
                "default_path": "/incoming/data.csv",
            })
            payload = self.connector.read({"operation": "text", "path": "/incoming/data.csv"})
        self.assertEqual(payload["status"], "ok")
        self.assertIn("a,b", payload["data"]["records"][0]["content"])
        validate_payload(payload)

    def test_read_binary_file_base64(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
            })
            payload = self.connector.read({"operation": "binary", "path": "/incoming/blob.bin"})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["records"][0]["content_base64"], "AAECAw==")

    def test_read_binary_file_returns_partial_when_truncated(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
            })
            payload = self.connector.read({"operation": "binary", "path": "/incoming/blob.bin", "max_bytes": 2})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "read_truncated")
        self.assertTrue(payload["data"]["metadata"]["truncated"])

    def test_read_directory(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
            })
            payload = self.connector.read({"operation": "directory", "path": "/incoming", "limit": 10})
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["metadata"]["entry_count"], 2)
        self.assertEqual(payload["data"]["records"][0]["name"], "blob.bin")

    def test_read_directory_returns_partial_when_limit_applies(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
            })
            payload = self.connector.read({"operation": "directory", "path": "/incoming", "limit": 1})
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["error"]["code"], "read_truncated")
        self.assertEqual(payload["data"]["metadata"]["returned_count"], 1)

    def test_read_missing_path_maps_read_error(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
            })
            payload = self.connector.read({"operation": "stat", "path": "/missing.txt"})
        self.assertEqual(payload["status"], "error")
        self.assertEqual(payload["error"]["code"], "read_error")

    def test_discover_returns_tree_preview(self):
        fake_paramiko = FakeParamikoModule()
        with patch("connectors.integrations.sftp.connector.importlib.import_module", return_value=fake_paramiko):
            self.connector.connect({
                "host": "sftp.local",
                "username": "demo",
                "password": "secret",
                "auth_mode": "password",
                "discover_paths": ["/"],
                "discover_max_depth": 2,
                "discover_max_entries": 10,
                "discover_per_directory_limit": 10,
            })
            items = self.connector.discover()
        tree_items = [item for item in items if item.get("type") == "tree"]
        self.assertTrue(tree_items)
        self.assertEqual(tree_items[0]["root_path"], "/")
        self.assertTrue(any(entry.get("path") == "/incoming" for entry in tree_items[0]["preview"]))


if __name__ == "__main__":
    unittest.main()

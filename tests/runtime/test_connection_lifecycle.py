import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.request import urlopen

from runtime.api.http_server import run_server
from runtime.config import RuntimeSettings
from runtime.storage.connection_store import ConnectionStore


class RuntimeConnectionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = RuntimeSettings(base_dir=Path(self.tmp.name), http_host='127.0.0.1', http_port=8878)
        store = ConnectionStore(settings=self.settings)
        store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'name': 'main', 'environment': 'prod', 'auth_mode': 'bearer', 'config': {'base_url': 'https://api.example.com'}})
        self.server = run_server(settings=self.settings)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        time.sleep(0.1)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)
        self.tmp.cleanup()

    def _get_json(self, path):
        with urlopen(f'http://{self.settings.http_host}:{self.settings.http_port}{path}') as resp:
            return resp.getcode(), json.loads(resp.read().decode())

    def test_connections_detail(self):
        code, payload = self._get_json('/connections/detail?tenant_id=t1&name=main')
        self.assertEqual(code, 200)
        self.assertEqual(payload['data']['connection']['name'], 'main')

    def test_connections_preflight(self):
        code, payload = self._get_json('/connections/preflight?tenant_id=t1&name=main')
        self.assertEqual(code, 200)
        self.assertEqual(payload['data']['status'], 'ok')
        self.assertTrue(payload['data']['checks']['record_present'])


if __name__ == '__main__':
    unittest.main()

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from runtime.api.http_server import RuntimeRequestHandler, run_server
from runtime.api.server_state import RuntimeServerState
from runtime.config import RuntimeSettings
from runtime.storage.connection_store import ConnectionStore


class RuntimeHTTPServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = RuntimeSettings(base_dir=Path(self.tmp.name), http_host='127.0.0.1', http_port=8877)
        self.server = run_server(settings=self.settings)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        time.sleep(0.1)
        self.server.RequestHandlerClass.state = RuntimeServerState(settings=self.settings)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)
        self.tmp.cleanup()

    def _get_json(self, path):
        with urlopen(f'http://{self.settings.http_host}:{self.settings.http_port}{path}') as resp:
            return resp.getcode(), json.loads(resp.read().decode())

    def _post_json(self, path, payload):
        req = Request(
            f'http://{self.settings.http_host}:{self.settings.http_port}{path}',
            data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urlopen(req) as resp:
            return resp.getcode(), json.loads(resp.read().decode())

    def test_server_state_describe(self):
        desc = RuntimeServerState(settings=self.settings).describe()
        self.assertEqual(desc['http_port'], 8877)

    def test_health_ready_version(self):
        for path in ['/health', '/ready', '/version']:
            code, payload = self._get_json(path)
            self.assertEqual(code, 200)
            self.assertIn('status', payload)

    def test_execute_and_runs_roundtrip(self):
        code, payload = self._post_json('/execute', {'connector_id': 'rest_api', 'operation': 'read', 'tenant_id': 't1'})
        self.assertEqual(code, 200)
        self.assertIn('status', payload)
        code, runs = self._get_json('/runs?tenant_id=t1')
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(runs['data']['items']), 1)

    def test_invalid_json(self):
        req = Request(
            f'http://{self.settings.http_host}:{self.settings.http_port}/execute',
            data=b'{bad',
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 400)

    def test_missing_fields(self):
        req = Request(
            f'http://{self.settings.http_host}:{self.settings.http_port}/execute',
            data=json.dumps({'connector_id': 'rest_api'}).encode(),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 400)

    def test_not_found(self):
        with self.assertRaises(HTTPError) as ctx:
            urlopen(f'http://{self.settings.http_host}:{self.settings.http_port}/nope')
        self.assertEqual(ctx.exception.code, 404)

    def test_archive_route_roundtrip(self):
        store = ConnectionStore(settings=self.settings)
        store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'name': 'main', 'config': {'base_url': 'https://api.example.com'}})
        RuntimeRequestHandler.state = RuntimeServerState(settings=self.settings)
        payload = RuntimeRequestHandler.state.app['routes']['/connections/archive'](tenant_id='t1', name='main')
        self.assertEqual(payload['data']['connection']['status'], 'archived')

    def test_http_surface_description(self):
        desc = RuntimeRequestHandler.describe_http_surface()
        self.assertIn('/ready', desc['get_routes'])
        self.assertIn('/connections/archive', desc['get_routes'])


if __name__ == '__main__':
    unittest.main()

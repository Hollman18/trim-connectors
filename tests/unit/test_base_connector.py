import unittest

from core.base_connector import BaseConnector
from core.errors import ConfigError


class DummyConnector(BaseConnector):
    connector_id = 'dummy'
    auth_type = 'ip_port'
    category = 'test'

    def connect(self, config: dict) -> bool:
        return True

    def read(self, query: dict) -> dict:
        return self.ok(self.source(host='dummy', source_type='test', vendor='dummy'), 'raw', [{'x': 1}], {})

    def test(self) -> dict:
        return self.ok(self.source(host='dummy', source_type='test', vendor='dummy'), 'raw', [{'test': 'ok'}], {})

    def discover(self) -> list:
        return []


class TestBaseConnector(unittest.TestCase):
    def setUp(self):
        self.c = DummyConnector()

    def test_ok_payload(self):
        payload = self.c.ok(self.c.source(host='h', source_type='test', vendor='v'), 'raw', [{'a': 1}], {})
        self.assertEqual(payload['status'], 'ok')
        self.assertEqual(payload['connector'], 'dummy')

    def test_partial_payload(self):
        payload = self.c.partial(self.c.source(host='h', source_type='test', vendor='v'), 'raw', [], {}, error={'code': 'x'})
        self.assertEqual(payload['status'], 'partial')
        self.assertIsNotNone(payload['error'])

    def test_fail_payload(self):
        payload = self.c.fail(message='boom', code='x')
        self.assertEqual(payload['status'], 'error')
        self.assertEqual(payload['error']['code'], 'x')

    def test_require_raises(self):
        with self.assertRaises(ConfigError):
            self.c.require({}, ['host'])

    def test_resolve_config(self):
        cfg = self.c.resolve_config({'host': '127.0.0.1'})
        self.assertEqual(cfg['host'], '127.0.0.1')


if __name__ == '__main__':
    unittest.main()

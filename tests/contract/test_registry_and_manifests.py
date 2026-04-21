import json
import unittest
from pathlib import Path

from core.registry import REGISTRY


class TestRegistryAndManifests(unittest.TestCase):
    def test_registry_not_empty(self):
        self.assertTrue(REGISTRY)

    def test_registry_values_have_entrypoint_format(self):
        for key, value in REGISTRY.items():
            self.assertIn(':', value, msg=key)
            self.assertIn('.', value, msg=key)

    def test_priority1_manifests_exist(self):
        root = Path('/root/trim-connectors/manifests')
        for connector_id in REGISTRY:
            self.assertTrue((root / f'{connector_id}.json').exists(), msg=connector_id)

    def test_priority1_manifests_have_basic_fields(self):
        root = Path('/root/trim-connectors/manifests')
        for connector_id in REGISTRY:
            payload = json.loads((root / f'{connector_id}.json').read_text())
            for key in ['connector_id', 'category', 'runtime', 'status', 'auth_type', 'recommended_library']:
                self.assertIn(key, payload, msg=f'{connector_id}:{key}')


if __name__ == '__main__':
    unittest.main()

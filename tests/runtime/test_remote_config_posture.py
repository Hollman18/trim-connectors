import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.services.edge_config_service import EdgeConfigService
from runtime.services.remote_secret_posture_service import RemoteSecretPostureService
from runtime.services.runtime_profile_service import RuntimeProfileService


class RuntimeRemoteConfigPostureTests(unittest.TestCase):
    def test_secret_posture_build(self):
        items = RemoteSecretPostureService().build()
        self.assertGreaterEqual(len(items), 2)

    def test_secret_posture_summary(self):
        summary = RemoteSecretPostureService().summarize()
        self.assertIn('count', summary)
        self.assertIn('kinds', summary)

    def test_config_payload_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
            service = EdgeConfigService(settings=settings, profile_service=RuntimeProfileService(settings=settings))
            payload = service.config_payload()
            self.assertEqual(payload['mode'], 'edge')
            self.assertIn('defaults', payload['config_layers'])
            self.assertIn('auth_token', payload['secret_refs'])

    def test_posture_summary(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
        service = EdgeConfigService(settings=settings, profile_service=RuntimeProfileService(settings=settings))
        summary = service.posture_summary()
        self.assertIn('layer_count', summary)
        self.assertTrue(summary['has_tenant_binding'])

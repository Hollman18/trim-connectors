import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.services.remote_bootstrap_service import RemoteBootstrapService
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService


class RuntimeRemoteBootstrapTests(unittest.TestCase):
    def test_prepare_edge_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01')
            service = RemoteBootstrapService(
                settings=settings,
                mode_service=RuntimeModeService(settings=settings),
                profile_service=RuntimeProfileService(settings=settings),
            )
            result = service.prepare()
            self.assertEqual(result['status'], 'ok')
            self.assertEqual(result['mode'], 'edge')
            self.assertTrue(result['checks']['remote_mode_selected'])

    def test_verify_edge_bootstrap(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01')
        service = RemoteBootstrapService(
            settings=settings,
            mode_service=RuntimeModeService(settings=settings),
            profile_service=RuntimeProfileService(settings=settings),
        )
        result = service.verify()
        self.assertTrue(result['checks']['remote_mode_selected'])

    def test_verify_blocks_non_remote_mode(self):
        settings = RuntimeSettings(runtime_mode='local', node_id='edge-01')
        service = RemoteBootstrapService(
            settings=settings,
            mode_service=RuntimeModeService(settings=settings),
            profile_service=RuntimeProfileService(settings=settings),
        )
        result = service.verify()
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('remote_mode_selected', result['reasons'])

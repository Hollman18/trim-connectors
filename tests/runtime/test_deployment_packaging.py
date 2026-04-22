import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.config import RuntimeSettings
from runtime.services.deployment_profile_service import DeploymentProfileService


class RuntimeDeploymentPackagingTests(unittest.TestCase):
    def test_deployment_profiles_service(self):
        items = DeploymentProfileService().list_profiles()
        self.assertGreaterEqual(len(items), 3)

    def test_deployment_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge')
            app = create_app(settings=settings)
            profiles = app['routes']['/deployment/profiles']()
            checks = app['routes']['/deployment/post-install-checks']()
            summary = app['routes']['/deployment/summary']()
            self.assertGreaterEqual(len(profiles['data']['items']), 1)
            self.assertEqual(checks['data']['status'], 'ok')
            self.assertGreaterEqual(summary['data']['profile_count'], 1)
            self.assertIn('checks_failed', summary['data'])

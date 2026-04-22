import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.config import RuntimeSettings
from runtime.services.family_preflight_service import FamilyPreflightService
from runtime.services.preflight_service import PreflightService
from runtime.services.readiness_gating_service import ReadinessGatingService


class RuntimeReadinessTests(unittest.TestCase):
    def test_preflight_service_known_connector(self):
        result = PreflightService().run('rest_api').to_dict()
        self.assertEqual(result['status'], 'ready_local')

    def test_family_preflight_ot_is_dependency_sensitive(self):
        result = FamilyPreflightService().run('opcua').to_dict()
        self.assertEqual(result['checks']['family'], 'ot')
        self.assertEqual(result['status'], 'ready_with_dependencies')

    def test_gating_service_preserves_known_status(self):
        service = ReadinessGatingService()
        self.assertEqual(service.classify({'status': 'ready_local'}), 'ready_local')

    def test_readiness_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            app = create_app(settings=settings)
            run_result = app['routes']['/readiness/run'](connector_id='rest_api', tenant_id='t1', profile='default')
            summary = app['routes']['/readiness/summary'](connector_id='rest_api', tenant_id='t1', profile='default')
            self.assertEqual(run_result['data']['status'], 'ready_local')
            self.assertEqual(summary['data']['count'], 1)
            self.assertIn('ready_local', summary['data']['by_status'])
            self.assertIn('api', summary['data']['by_family'])
            self.assertGreaterEqual(len(summary['data']['evidence_ids']), 1)

import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.config import RuntimeSettings


class RuntimeOperabilityTests(unittest.TestCase):
    def test_diagnostics_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01')
            app = create_app(settings=settings)
            diagnostics = app['routes']['/diagnostics']()
            self.assertTrue(diagnostics['data']['sanitized'])
            self.assertEqual(diagnostics['data']['identity']['node_id'], 'edge-01')
            self.assertIn('policy', diagnostics['data'])

    def test_run_detail_includes_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            app = create_app(settings=settings)
            execute = app['routes']['/execute']({'connector_id': 'rest_api', 'operation': 'read', 'tenant_id': 't1'})
            run_id = execute['metadata']['runtime']['run_id']
            detail = app['routes']['/run'](run_id)
            self.assertEqual(detail['data']['timeline']['run_id'], run_id)
            self.assertGreaterEqual(detail['data']['timeline']['event_count'], 1)

    def test_operability_summary_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge')
            app = create_app(settings=settings)
            payload = app['routes']['/operability/summary']()
            self.assertIn('runs', payload['data'])
            self.assertIn('edge_status', payload['data'])
            self.assertIn('readiness_sample', payload['data'])
            self.assertIn('support_flags', payload['data'])

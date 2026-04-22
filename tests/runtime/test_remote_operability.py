import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.config import RuntimeSettings


class RuntimeRemoteOperabilityTests(unittest.TestCase):
    def test_remote_diagnostics_and_troubleshooting(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
            app = create_app(settings=settings)
            app['routes']['/edge/register']()
            app['routes']['/edge/heartbeat']()
            diagnostics = app['routes']['/edge/diagnostics']()
            troubleshooting = app['routes']['/edge/troubleshooting']()
            self.assertTrue(diagnostics['data']['sanitized'])
            self.assertIn('host_readiness', diagnostics['data'])
            self.assertIn('flags', troubleshooting['data'])
            self.assertIn('recommended_next_steps', troubleshooting['data'])

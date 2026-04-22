import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.config import RuntimeSettings
from runtime.services.remote_bootstrap_service import RemoteBootstrapService
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService


class RuntimeRemoteSimulationTests(unittest.TestCase):
    def test_remote_bootstrap_blocks_local_mode(self):
        settings = RuntimeSettings(runtime_mode='local', node_id='edge-01')
        service = RemoteBootstrapService(
            settings=settings,
            mode_service=RuntimeModeService(settings=settings),
            profile_service=RuntimeProfileService(settings=settings),
        )
        result = service.prepare()
        self.assertEqual(result['status'], 'blocked')

    def test_edge_troubleshooting_before_registration(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01')
            app = create_app(settings=settings)
            troubleshooting = app['routes']['/edge/troubleshooting']()
            self.assertIn('registration_not_ready', troubleshooting['data']['reasons'])

    def test_edge_degraded_state_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
            app = create_app(settings=settings)
            app['routes']['/edge/register']()
            app['routes']['/edge/heartbeat']()
            app['routes']['/edge/events']()
            payload = app['routes']['/edge/troubleshooting']()
            self.assertIn('flags', payload['data'])

    def test_remote_host_not_ready_without_node(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='')
        app = create_app(settings=settings)
        diagnostics = app['routes']['/edge/diagnostics']()
        self.assertIn('node_id_defined', diagnostics['data']['host_readiness']['reasons'])

    def test_remote_boundary_approval_required_for_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
            app = create_app(settings=settings)
            result = app['routes']['/execute']({'connector_id': 'rest_api', 'operation': 'write', 'tenant_id': 'tenant-a'})
            self.assertEqual(result['status'], 'approval_required')

import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.config import RuntimeSettings
from runtime.services.remote_operation_boundary_service import RemoteOperationBoundaryService
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService


class RuntimeEdgeModeTests(unittest.TestCase):
    def test_runtime_mode_service_edge(self):
        settings = RuntimeSettings(runtime_mode='edge')
        service = RuntimeModeService(settings=settings)
        self.assertEqual(service.describe()['mode'], 'edge')

    def test_edge_routes_emit_identity_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a', site_id='plant-1')
            app = create_app(settings=settings)
            identity = app['routes']['/edge/identity']()
            registration = app['routes']['/edge/register']()
            heartbeat = app['routes']['/edge/heartbeat']()
            status = app['routes']['/edge/status']()
            events = app['routes']['/edge/events']()
            self.assertEqual(identity['data']['node_id'], 'edge-01')
            self.assertEqual(registration['data']['status'], 'registration_ready')
            self.assertEqual(heartbeat['data']['heartbeat']['status'], 'alive')
            self.assertEqual(status['data']['registration_state'], 'heartbeat_ready')
            self.assertGreaterEqual(events['data']['count'], 2)

    def test_edge_profile_and_config(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a', site_id='plant-1')
        profile = RuntimeProfileService(settings=settings).describe()
        self.assertEqual(profile['mode'], 'edge')
        self.assertIn('auth_token', profile['secret_refs'])

    def test_remote_boundary_blocks_mutating_operation(self):
        service = RemoteOperationBoundaryService()
        result = service.evaluate('write', 'edge')
        self.assertEqual(result['status'], 'approval_required')

    def test_edge_config_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01')
            app = create_app(settings=settings)
            payload = app['routes']['/edge/config/apply']()
            self.assertEqual(payload['data']['status'], 'accepted')

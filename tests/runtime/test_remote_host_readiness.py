import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.services.remote_host_readiness_service import RemoteHostReadinessService
from runtime.services.runtime_mode_service import RuntimeModeService


class RuntimeRemoteHostReadinessTests(unittest.TestCase):
    def test_ready_local_remote_when_identity_is_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp), runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
            service = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings))
            result = service.run().to_dict()
            self.assertEqual(result['status'], 'ready_local_remote')

    def test_needs_operator_action_without_tenant_or_site(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01')
        service = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings))
        result = service.run().to_dict()
        self.assertEqual(result['status'], 'needs_operator_action')

    def test_blocked_by_host_when_not_remote_mode(self):
        settings = RuntimeSettings(runtime_mode='local', node_id='edge-01')
        service = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings))
        result = service.run().to_dict()
        self.assertEqual(result['status'], 'blocked_by_host')

    def test_blocked_by_dependency_when_missing_node_id(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='')
        service = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings))
        result = service.run().to_dict()
        self.assertEqual(result['status'], 'blocked_by_dependency')
        self.assertIn('node_id_defined', result['reasons'])

    def test_summary_shape(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01')
        service = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings))
        summary = service.summarize()
        self.assertIn('passed_count', summary)
        self.assertIn('total_checks', summary)

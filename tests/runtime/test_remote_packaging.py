import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.services.deployment_profile_service import DeploymentProfileService
from runtime.services.remote_host_readiness_service import RemoteHostReadinessService
from runtime.services.remote_install_summary_service import RemoteInstallSummaryService
from runtime.services.runtime_mode_service import RuntimeModeService


class RuntimeRemotePackagingTests(unittest.TestCase):
    def test_edge_profile_exists(self):
        profiles = DeploymentProfileService().list_profiles()
        names = [item['profile'] for item in profiles]
        self.assertIn('edge-node', names)

    def test_remote_install_summary(self):
        settings = RuntimeSettings(runtime_mode='edge', node_id='edge-01', default_tenant_id='tenant-a')
        readiness = RemoteHostReadinessService(settings=settings, mode_service=RuntimeModeService(settings=settings)).run().to_dict()
        summary = RemoteInstallSummaryService().build(DeploymentProfileService().list_profiles(), readiness)
        self.assertIn('recommended_next_steps', summary)
        self.assertGreaterEqual(summary['profile_count'], 1)

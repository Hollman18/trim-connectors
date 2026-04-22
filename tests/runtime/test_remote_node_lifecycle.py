import unittest

from runtime.services.edge_registration_service import EdgeRegistrationService
from runtime.services.edge_config_service import EdgeConfigService
from runtime.services.node_identity_service import NodeIdentityService
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService
from runtime.config import RuntimeSettings
from runtime.services.remote_node_lifecycle_service import RemoteNodeLifecycleService


class RuntimeRemoteNodeLifecycleTests(unittest.TestCase):
    def test_registration_active_and_config_applied(self):
        service = RemoteNodeLifecycleService(node_id='edge-01')
        registration = service.mark_registration_ready()
        active = service.mark_active()
        applied = service.mark_config_applied()
        self.assertEqual(registration['status'], 'registration_ready')
        self.assertEqual(active['status'], 'active')
        self.assertEqual(applied['status'], 'config_applied')
        self.assertIsNotNone(applied['last_config_apply_at'])

    def test_registered_and_degraded_states(self):
        service = RemoteNodeLifecycleService(node_id='edge-01')
        registered = service.mark_registered()
        degraded = service.mark_degraded('heartbeat_timeout')
        self.assertEqual(registered['status'], 'registered')
        self.assertEqual(degraded['status'], 'degraded')
        self.assertEqual(degraded['status_reason'], 'heartbeat_timeout')

    def test_compact_summary_shape(self):
        service = RemoteNodeLifecycleService(node_id='edge-01')
        service.mark_registration_ready()
        summary = service.compact_summary()
        self.assertIn('status', summary)
        self.assertIn('has_registration', summary)

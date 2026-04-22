from __future__ import annotations

from runtime.config import RuntimeSettings
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.node_identity_service import NodeIdentityService


class DiagnosticsService:
    def __init__(self, settings: RuntimeSettings, mode_service: RuntimeModeService, node_identity_service: NodeIdentityService):
        self.settings = settings
        self.mode_service = mode_service
        self.node_identity_service = node_identity_service

    def bundle(self, policy_summary=None, store_summary=None, observability_summary=None):
        return {
            'settings': self.settings.describe(),
            'mode': self.mode_service.describe(),
            'identity': self.node_identity_service.get_identity().to_dict(),
            'policy': policy_summary or {},
            'stores': store_summary or {},
            'observability': observability_summary or {},
            'sanitized': True,
        }

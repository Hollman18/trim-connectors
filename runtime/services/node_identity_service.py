from __future__ import annotations

from runtime.models.node_identity import NodeIdentity
from runtime.config import RuntimeSettings
from runtime.services.runtime_mode_service import RuntimeModeService


class NodeIdentityService:
    def __init__(self, settings: RuntimeSettings | None = None, mode_service: RuntimeModeService | None = None):
        self.settings = settings or RuntimeSettings()
        self.mode_service = mode_service or RuntimeModeService(settings=self.settings)

    def get_identity(self):
        mode = self.mode_service.resolve_mode(getattr(self.settings, 'runtime_mode', 'local'))
        return NodeIdentity(
            node_id=getattr(self.settings, 'node_id', 'local-node'),
            tenant_id=getattr(self.settings, 'default_tenant_id', None),
            site_id=getattr(self.settings, 'site_id', None),
            mode=mode,
            runtime_id=f"runtime::{getattr(self.settings, 'node_id', 'local-node')}",
        )

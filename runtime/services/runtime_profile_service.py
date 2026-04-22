from __future__ import annotations

from runtime.models.runtime_profile import RuntimeProfile
from runtime.config import RuntimeSettings
from runtime.services.runtime_mode_service import RuntimeModeService


class RuntimeProfileService:
    def __init__(self, settings: RuntimeSettings | None = None, mode_service: RuntimeModeService | None = None):
        self.settings = settings or RuntimeSettings()
        self.mode_service = mode_service or RuntimeModeService(settings=self.settings)

    def build_profile(self):
        mode = self.mode_service.resolve_mode(self.settings.runtime_mode)
        return RuntimeProfile(
            profile_name=f'{mode}-profile',
            mode=mode,
            config_layers=['defaults', 'base_dir', 'runtime_mode', 'tenant_site'],
            secret_refs={
                'auth_token': 'secret://runtime/auth_token',
                'api_key': 'secret://runtime/api_key',
            },
            tenant_id=self.settings.default_tenant_id,
            site_id=self.settings.site_id,
        )

    def describe(self):
        return self.build_profile().to_dict()

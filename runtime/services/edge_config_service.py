from __future__ import annotations

from runtime.config import RuntimeSettings
from runtime.models.remote_config_payload import RemoteConfigPayload
from runtime.services.remote_secret_posture_service import RemoteSecretPostureService
from runtime.services.runtime_profile_service import RuntimeProfileService


class EdgeConfigService:
    def __init__(self, settings: RuntimeSettings | None = None, profile_service: RuntimeProfileService | None = None, secret_posture_service: RemoteSecretPostureService | None = None):
        self.settings = settings or RuntimeSettings()
        self.profile_service = profile_service or RuntimeProfileService(settings=self.settings)
        self.secret_posture_service = secret_posture_service or RemoteSecretPostureService()

    def config_snapshot(self):
        return {
            'runtime_mode': self.settings.runtime_mode,
            'node_id': self.settings.node_id,
            'tenant_id': self.settings.default_tenant_id,
            'site_id': self.settings.site_id,
            'base_dir': str(self.settings.base_dir),
            'profile': self.profile_service.describe(),
            'secret_refs_only': True,
            'secret_posture': self.secret_posture_service.build(),
            'secret_summary': self.secret_posture_service.summarize(),
        }

    def config_payload(self):
        return RemoteConfigPayload(
            mode=self.settings.runtime_mode,
            config_layers=['defaults', 'profile', 'environment', 'tenant_site', 'edge_local_override'],
            secret_refs={item['name']: item['ref'] for item in self.secret_posture_service.build()},
            values={
                'node_id': self.settings.node_id,
                'tenant_id': self.settings.default_tenant_id,
                'site_id': self.settings.site_id,
            },
        ).to_dict()

    def posture_summary(self):
        payload = self.config_payload()
        return {
            'mode': payload['mode'],
            'layer_count': len(payload['config_layers']),
            'secret_ref_count': len(payload['secret_refs']),
            'has_tenant_binding': bool(payload['values'].get('tenant_id')),
            'has_site_binding': bool(payload['values'].get('site_id')),
        }

    def apply_config_payload(self, payload: dict):
        return {
            'status': 'accepted',
            'applied_keys': sorted(payload.keys()),
            'mode': self.settings.runtime_mode,
        }

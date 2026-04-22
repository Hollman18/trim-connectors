from __future__ import annotations

from runtime.config import RuntimeSettings
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService


class RemoteBootstrapService:
    def __init__(self, settings: RuntimeSettings, mode_service: RuntimeModeService, profile_service: RuntimeProfileService):
        self.settings = settings
        self.mode_service = mode_service
        self.profile_service = profile_service

    def prepare(self):
        mode = self.mode_service.resolve_mode(self.settings.runtime_mode)
        profile = self.profile_service.describe()
        remote_ready = mode in {'edge', 'remote_managed'}
        checks = {
            'remote_mode_selected': remote_ready,
            'base_dir_defined': bool(self.settings.base_dir),
            'node_id_defined': bool(self.settings.node_id),
            'http_binding_defined': bool(self.settings.http_host and self.settings.http_port),
        }
        return {
            'status': 'ok' if remote_ready else 'blocked',
            'mode': mode,
            'profile': profile,
            'checks': checks,
            'paths': {
                'base_dir': str(self.settings.base_dir),
                'runs_path': str(self.settings.runs_path),
                'evidence_path': str(self.settings.evidence_path),
            },
            'next_steps': ['verify_edge_runtime', 'check_remote_host_readiness'],
        }

    def verify(self):
        checks = {
            'remote_mode_selected': self.settings.runtime_mode in {'edge', 'remote_managed'},
            'base_dir_defined': bool(self.settings.base_dir),
            'node_id_defined': bool(self.settings.node_id),
        }
        return {
            'status': 'ok' if all(checks.values()) else 'blocked',
            'checks': checks,
            'reasons': [key for key, value in checks.items() if not value],
        }

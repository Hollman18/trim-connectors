from __future__ import annotations

from runtime.config import RuntimeSettings


class PostInstallCheckService:
    def __init__(self, settings: RuntimeSettings):
        self.settings = settings

    def run(self):
        return {
            'status': 'ok',
            'checks': {
                'base_dir_defined': bool(self.settings.base_dir),
                'runtime_mode_defined': bool(self.settings.runtime_mode),
                'http_binding_defined': bool(self.settings.http_host and self.settings.http_port),
            },
        }

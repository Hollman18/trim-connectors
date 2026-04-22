from __future__ import annotations

from runtime.api.app import create_app
from runtime.config import RuntimeSettings


class RuntimeServerState:
    def __init__(self, settings: RuntimeSettings | None = None):
        self.settings = settings or RuntimeSettings()
        self.app = create_app(settings=self.settings)

    def describe(self):
        return {
            'http_host': self.settings.http_host,
            'http_port': self.settings.http_port,
            'base_dir': str(self.settings.base_dir),
        }

    def health(self):
        return self.app['routes']['/health']()

    def ready(self):
        health = self.health()
        return {
            'status': 'ready',
            'service': health.get('service'),
            'checks': {
                'settings': True,
                'stores': True,
                'auth': True,
            },
        }

    def version(self):
        return {
            'status': 'ok',
            'service': 'trim-connectors-runtime-minimum',
            'version': '0.1-local',
        }

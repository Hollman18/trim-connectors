from __future__ import annotations

from runtime.config import RuntimeSettings


class RuntimeModeService:
    ALLOWED_MODES = {'local', 'integrated', 'edge', 'remote_managed'}

    def __init__(self, settings: RuntimeSettings | None = None):
        self.settings = settings or RuntimeSettings()

    def resolve_mode(self, explicit_mode: str | None = None):
        mode = explicit_mode or getattr(self.settings, 'runtime_mode', 'local')
        if mode not in self.ALLOWED_MODES:
            raise ValueError(f'invalid_runtime_mode:{mode}')
        return mode

    def describe(self, explicit_mode: str | None = None):
        mode = self.resolve_mode(explicit_mode)
        return {
            'mode': mode,
            'allowed_modes': sorted(self.ALLOWED_MODES),
            'is_remote_like': mode in {'edge', 'remote_managed'},
        }

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from runtime.config import RuntimeSettings


class StateStore:
    """File-backed state store for the minimum runtime."""

    def __init__(self, settings: RuntimeSettings | None = None, storage_path: str | None = None):
        self.settings = settings or RuntimeSettings()
        self.storage_path = Path(storage_path) if storage_path else self.settings.state_path
        self._state = {}
        if self.storage_path and self.storage_path.exists():
            self._state = json.loads(self.storage_path.read_text())

    def _flush(self):
        if self.storage_path:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            self.storage_path.write_text(json.dumps(self._state, indent=2))

    def describe(self):
        return {
            'storage_path': str(self.storage_path) if self.storage_path else None,
            'count': len(self._state),
        }

    def get(self, key, default=None):
        payload = self._state.get(key)
        if payload is None:
            return default
        if isinstance(payload, dict) and 'value' in payload:
            return payload['value']
        return payload

    def set(self, key, value):
        now = datetime.now(timezone.utc).isoformat()
        self._state[key] = {
            'value': value,
            'updated_at': now,
        }
        self._flush()
        return value

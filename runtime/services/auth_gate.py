from __future__ import annotations

import json
from pathlib import Path

from runtime.config import RuntimeSettings


class AuthGate:
    """Local auth gate supporting both legacy tokens[] and token->actor mappings."""

    def __init__(self, settings: RuntimeSettings | None = None, config_path: str | None = None):
        self.settings = settings or RuntimeSettings()
        self.config_path = Path(config_path) if config_path else self.settings.auth_tokens_path

    def _load_payload(self):
        if not self.config_path.exists():
            return {}
        return json.loads(self.config_path.read_text())

    def _load_tokens(self):
        payload = self._load_payload()
        return payload.get('tokens', [])

    def authenticate(self, token: str | None):
        payload = self._load_payload()
        tokens = payload.get('tokens', [])
        token_map = payload.get('token_map', {})
        if not tokens and not token_map:
            return {'allowed': True, 'actor_id': None, 'mode': 'open'}
        if token and token in token_map:
            actor = token_map[token]
            actor_id = actor if isinstance(actor, str) else actor.get('actor_id')
            return {'allowed': True, 'actor_id': actor_id, 'mode': 'token_map'}
        if token and token in tokens:
            return {'allowed': True, 'actor_id': None, 'mode': 'token_list'}
        return {'allowed': False, 'actor_id': None, 'mode': 'denied'}

    def is_allowed(self, token: str | None) -> bool:
        return self.authenticate(token)['allowed']

    def describe(self):
        payload = self._load_payload()
        tokens = payload.get('tokens', [])
        token_map = payload.get('token_map', {})
        return {
            'enabled': bool(tokens or token_map),
            'token_count': len(tokens),
            'mapped_token_count': len(token_map),
            'config_path': str(self.config_path),
        }

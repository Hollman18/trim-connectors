from __future__ import annotations

import json
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.storage.connection_store import ConnectionStore


class TenantConnectionResolver:
    """Local tenant-aware connection resolver with support for stored definitions."""

    def __init__(self, settings: RuntimeSettings | None = None, base_dir: str | None = None, connection_store: ConnectionStore | None = None):
        self.settings = settings or RuntimeSettings()
        self.base_dir = Path(base_dir) if base_dir else self.settings.tenants_dir
        self.connection_store = connection_store or ConnectionStore(settings=self.settings)

    def _safe_name(self, value: str) -> str:
        if not value or '/' in value or '..' in value or '\\' in value:
            raise ValueError('unsafe tenant or connection reference')
        return value

    def resolve(self, tenant_id: str | None, connection_ref):
        if isinstance(connection_ref, dict):
            return connection_ref
        if connection_ref:
            stored = self.connection_store.get_by_name(tenant_id, str(connection_ref))
            if stored:
                base = dict(stored.get('config', {}))
                base['_connection_meta'] = {
                    'name': stored.get('name'),
                    'connector_id': stored.get('connector_id'),
                    'tenant_id': stored.get('tenant_id'),
                    'environment': stored.get('environment'),
                    'auth_mode': stored.get('auth_mode'),
                    'tags': stored.get('tags', []),
                }
                return base

            path = Path(str(connection_ref))
            if path.exists() and path.is_file():
                return json.loads(path.read_text())
        if tenant_id and connection_ref:
            tenant = self._safe_name(tenant_id)
            ref = self._safe_name(str(connection_ref))
            path = self.base_dir / tenant / 'connections' / f'{ref}.json'
            if path.exists():
                return json.loads(path.read_text())
        if connection_ref is None:
            return {}
        raise FileNotFoundError(f'tenant connection ref not found: tenant={tenant_id} ref={connection_ref}')

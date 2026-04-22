from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from runtime.config import RuntimeSettings


class ConnectionStore:
    """File-backed connection definition store for the minimum runtime."""

    VALID_STATUSES = {'draft', 'ready', 'error', 'archived'}

    def __init__(self, settings: RuntimeSettings | None = None, storage_path: str | None = None):
        self.settings = settings or RuntimeSettings()
        default_path = self.settings.base_dir / 'connections.json'
        self.storage_path = Path(storage_path) if storage_path else default_path
        self._payload = {'next_id': 1, 'items': []}
        if self.storage_path.exists():
            raw = json.loads(self.storage_path.read_text())
            if isinstance(raw, list):
                self._payload = {'next_id': len(raw) + 1, 'items': raw}
            else:
                self._payload = raw

    def _flush(self):
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(json.dumps(self._payload, indent=2, sort_keys=True))

    def _items(self):
        return self._payload.setdefault('items', [])

    def _next_id(self):
        value = self._payload.get('next_id', 1)
        self._payload['next_id'] = value + 1
        return value

    def save(self, connection: dict):
        record = dict(connection)
        now = datetime.now(timezone.utc).isoformat()
        record.setdefault('connection_id', self._next_id())
        record.setdefault('created_at', now)
        record.setdefault('status', 'draft')
        record.setdefault('last_test', None)
        record.setdefault('last_preflight', None)
        record['updated_at'] = now
        self._items().append(record)
        self._flush()
        return record

    def update(self, tenant_id: str | None, name: str, patch: dict):
        record = self.get_by_name(tenant_id, name)
        if not record:
            return None
        record.update(dict(patch))
        record['updated_at'] = datetime.now(timezone.utc).isoformat()
        self._flush()
        return record

    def mark_preflight(self, tenant_id: str | None, name: str, result: dict):
        status = 'ready' if result.get('status') == 'ok' else 'error'
        return self.update(tenant_id, name, {'last_preflight': result, 'status': status})

    def mark_test(self, tenant_id: str | None, name: str, result: dict):
        status = 'ready' if result.get('status') == 'ok' else 'error'
        return self.update(tenant_id, name, {'last_test': result, 'status': status})

    def describe(self):
        return {
            'storage_path': str(self.storage_path),
            'count': len(self._items()),
            'valid_statuses': sorted(self.VALID_STATUSES),
        }

    def list_connections(self, tenant_id: str | None = None, connector_id: str | None = None, status: str | None = None):
        items = list(self._items())
        if tenant_id is not None:
            items = [item for item in items if item.get('tenant_id') == tenant_id]
        if connector_id is not None:
            items = [item for item in items if item.get('connector_id') == connector_id]
        if status is not None:
            items = [item for item in items if item.get('status') == status]
        return items

    def get_by_name(self, tenant_id: str | None, name: str):
        for item in self._items():
            if item.get('name') == name and item.get('tenant_id') == tenant_id:
                return item
        return None

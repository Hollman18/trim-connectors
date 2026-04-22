from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from runtime.config import RuntimeSettings


class RunStore:
    """File-backed run store for the minimum runtime."""

    VALID_STATUSES = {'pending', 'running', 'completed', 'failed', 'blocked', 'ok', 'done'}
    FINAL_STATUSES = {'completed', 'failed', 'blocked', 'ok', 'done'}

    def __init__(self, settings: RuntimeSettings | None = None, storage_path: str | None = None):
        self.settings = settings or RuntimeSettings()
        self.storage_path = Path(storage_path) if storage_path else self.settings.runs_path
        self._payload = {'next_id': 1, 'items': []}
        if self.storage_path and self.storage_path.exists():
            raw = json.loads(self.storage_path.read_text())
            if isinstance(raw, list):
                self._payload = {'next_id': len(raw) + 1, 'items': raw}
            else:
                self._payload = raw

    def _flush(self):
        if self.storage_path:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            self.storage_path.write_text(json.dumps(self._payload, indent=2, sort_keys=True))

    def _items(self):
        return self._payload.setdefault('items', [])

    def _next_id(self):
        run_id = self._payload.get('next_id', 1)
        self._payload['next_id'] = run_id + 1
        return run_id

    def save(self, run):
        run = dict(run)
        status = run.get('status', 'pending')
        if status not in self.VALID_STATUSES:
            raise ValueError(f'invalid_run_status:{status}')
        now = datetime.now(timezone.utc).isoformat()
        run.setdefault('run_id', self._next_id())
        run.setdefault('created_at', now)
        run.setdefault('outcome', 'unknown')
        run['updated_at'] = now
        self._items().append(run)
        self._flush()
        return run

    def update_status(self, run_id: int, status: str, outcome: str | None = None):
        if status not in self.VALID_STATUSES:
            raise ValueError(f'invalid_run_status:{status}')
        run = self.get(run_id)
        if not run:
            return None
        current = run.get('status')
        if current in self.FINAL_STATUSES and current not in {'ok', 'done'} and status != current:
            raise ValueError(f'invalid_run_transition:{current}->{status}')
        run['status'] = status
        if outcome is not None:
            run['outcome'] = outcome
        run['updated_at'] = datetime.now(timezone.utc).isoformat()
        self._flush()
        return run

    def describe(self):
        return {
            'storage_path': str(self.storage_path) if self.storage_path else None,
            'count': len(self._items()),
            'valid_statuses': sorted(self.VALID_STATUSES),
        }

    def get(self, run_id: int):
        for run in self._items():
            if run.get('run_id') == run_id:
                return run
        return None

    def list_runs(self, tenant_id: str | None = None, limit: int | None = None, status: str | None = None):
        items = list(self._items())
        if tenant_id is not None:
            items = [run for run in items if run.get('tenant_id') == tenant_id]
        if status is not None:
            items = [run for run in items if run.get('status') == status]
        if limit is not None:
            items = items[-limit:]
        return items

    def summarize(self, tenant_id: str | None = None):
        items = self.list_runs(tenant_id=tenant_id)
        counts = {status: 0 for status in sorted(self.VALID_STATUSES)}
        for item in items:
            counts[item.get('status', 'pending')] = counts.get(item.get('status', 'pending'), 0) + 1
        return {
            'count': len(items),
            'by_status': counts,
            'last_run_id': items[-1]['run_id'] if items else None,
        }

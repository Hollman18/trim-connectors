from __future__ import annotations

import json
from datetime import UTC, datetime

from runtime.config import RuntimeSettings


class EvidenceStore:
    def __init__(self, settings: RuntimeSettings | None = None):
        self.settings = settings or RuntimeSettings()
        self.path = getattr(self.settings, 'evidence_store_path', None) or getattr(self.settings, 'evidence_path')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text(json.dumps({'next_id': 1, 'items': []}, indent=2))

    def _read(self):
        return json.loads(self.path.read_text())

    def _write(self, payload):
        self.path.write_text(json.dumps(payload, indent=2, sort_keys=True))

    def save(self, evidence):
        payload = self._read()
        evidence_id = payload['next_id']
        now = datetime.now(UTC).isoformat()
        record = {
            'evidence_id': evidence_id,
            'tenant_id': evidence.get('tenant_id'),
            'actor_id': evidence.get('actor_id'),
            'connector_id': evidence.get('connector_id'),
            'operation': evidence.get('operation'),
            'run_id': evidence.get('run_id'),
            'outcome': evidence.get('outcome', 'unknown'),
            'status': evidence.get('status', 'recorded'),
            'evidence_type': evidence.get('evidence_type', 'runtime_execution'),
            'evidence_source': evidence.get('evidence_source', 'runtime'),
            'validation_scope': evidence.get('validation_scope', 'local'),
            'environment': evidence.get('environment'),
            'promotion_hint': evidence.get('promotion_hint', 'local_only'),
            'summary': evidence.get('summary'),
            'created_at': now,
            'updated_at': now,
        }
        payload['items'].append(record)
        payload['next_id'] = evidence_id + 1
        self._write(payload)
        return record

    def get(self, evidence_id):
        payload = self._read()
        for item in payload['items']:
            if item['evidence_id'] == evidence_id:
                return item
        return None

    def update_status(self, evidence_id, status):
        payload = self._read()
        now = datetime.now(UTC).isoformat()
        for item in payload['items']:
            if item['evidence_id'] == evidence_id:
                item['status'] = status
                item['updated_at'] = now
                self._write(payload)
                return item
        return None

    def list_evidence(self, tenant_id=None, run_id=None, status=None):
        payload = self._read()
        results = []
        for item in payload['items']:
            if tenant_id and item.get('tenant_id') != tenant_id:
                continue
            if run_id is not None and item.get('run_id') != run_id:
                continue
            if status and item.get('status') != status:
                continue
            results.append(item)
        return results

    def describe(self):
        payload = self._read()
        return {
            'path': str(self.path),
            'records': len(payload.get('items', [])),
            'supports_filters': ['tenant_id', 'run_id', 'status'],
            'supports_fields': ['evidence_type', 'evidence_source', 'validation_scope', 'environment', 'promotion_hint', 'summary'],
        }

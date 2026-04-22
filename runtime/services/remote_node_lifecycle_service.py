from __future__ import annotations

from datetime import UTC, datetime

from runtime.models.remote_node_status import RemoteNodeStatus


class RemoteNodeLifecycleService:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self._status = RemoteNodeStatus(node_id=node_id, status='idle')

    def mark_registration_ready(self):
        self._status.status = 'registration_ready'
        self._status.last_registration_at = datetime.now(UTC).isoformat()
        self._status.status_reason = 'registration_payload_prepared'
        return self._status.to_dict()

    def mark_registered(self):
        self._status.status = 'registered'
        self._status.status_reason = 'registration_acknowledged'
        return self._status.to_dict()

    def mark_active(self):
        self._status.status = 'active'
        self._status.last_seen_at = datetime.now(UTC).isoformat()
        self._status.status_reason = 'heartbeat_emitted'
        return self._status.to_dict()

    def mark_degraded(self, reason: str = 'remote_degradation_detected'):
        self._status.status = 'degraded'
        self._status.status_reason = reason
        return self._status.to_dict()

    def mark_config_applied(self):
        self._status.status = 'config_applied'
        self._status.last_config_apply_at = datetime.now(UTC).isoformat()
        self._status.status_reason = 'config_apply_acknowledged'
        return self._status.to_dict()

    def summary(self):
        return self._status.to_dict()

    def compact_summary(self):
        summary = self.summary()
        return {
            'status': summary['status'],
            'status_reason': summary['status_reason'],
            'has_seen': bool(summary['last_seen_at']),
            'has_registration': bool(summary['last_registration_at']),
            'has_config_apply': bool(summary['last_config_apply_at']),
        }

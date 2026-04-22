from __future__ import annotations

from datetime import UTC, datetime

from runtime.models.edge_event import EdgeEvent
from runtime.services.edge_config_service import EdgeConfigService
from runtime.services.node_identity_service import NodeIdentityService
from runtime.services.remote_node_lifecycle_service import RemoteNodeLifecycleService
from runtime.services.runtime_mode_service import RuntimeModeService


class EdgeRegistrationService:
    def __init__(self, node_identity_service: NodeIdentityService, mode_service: RuntimeModeService, edge_config_service: EdgeConfigService | None = None):
        self.node_identity_service = node_identity_service
        self.mode_service = mode_service
        self.edge_config_service = edge_config_service
        self._events = []
        self._last_seen_at = None
        self._registration_state = 'idle'
        node_id = self.node_identity_service.get_identity().node_id
        self.lifecycle = RemoteNodeLifecycleService(node_id=node_id)

    def _record(self, event_type: str, payload: dict):
        event = EdgeEvent(event_type, payload).to_dict()
        self._events.append(event)
        return event

    def registration_payload(self):
        identity = self.node_identity_service.get_identity().to_dict()
        payload = {
            'identity': identity,
            'mode': self.mode_service.describe(identity['mode']),
            'config': self.edge_config_service.config_snapshot() if self.edge_config_service else None,
            'status': 'registration_ready',
        }
        self._registration_state = 'registration_ready'
        self.lifecycle.mark_registration_ready()
        self._record('edge.registration.prepared', payload)
        return payload

    def acknowledge_registration(self):
        self._registration_state = 'registered'
        lifecycle = self.lifecycle.mark_registered()
        self._record('edge.registration.acknowledged', lifecycle)
        return lifecycle

    def heartbeat_payload(self):
        identity = self.node_identity_service.get_identity().to_dict()
        self._last_seen_at = datetime.now(UTC).isoformat()
        payload = {
            'identity': identity,
            'heartbeat': {
                'status': 'alive',
                'mode': identity['mode'],
                'last_seen_at': self._last_seen_at,
            },
        }
        self._registration_state = 'heartbeat_ready'
        self.lifecycle.mark_active()
        self._record('edge.heartbeat.prepared', payload)
        return payload

    def mark_degraded(self, reason: str = 'remote_degradation_detected'):
        self._registration_state = 'degraded'
        lifecycle = self.lifecycle.mark_degraded(reason)
        self._record('edge.degraded', lifecycle)
        return lifecycle

    def config_payload(self):
        payload = {
            'identity': self.node_identity_service.get_identity().to_dict(),
            'config': self.edge_config_service.config_snapshot() if self.edge_config_service else None,
            'status': 'config_ready',
        }
        self._registration_state = 'config_ready'
        self._record('edge.config.prepared', payload)
        return payload

    def apply_payload(self, payload: dict):
        result = self.edge_config_service.apply_config_payload(payload) if self.edge_config_service else {'status': 'ignored'}
        self._registration_state = 'config_applied'
        self.lifecycle.mark_config_applied()
        self._record('edge.config.applied', result)
        return result

    def status_summary(self):
        lifecycle = self.lifecycle.summary()
        return {
            'registration_state': self._registration_state,
            'last_seen_at': self._last_seen_at,
            'event_count': len(self._events),
            'lifecycle': lifecycle,
        }

    def list_events(self):
        return list(self._events)

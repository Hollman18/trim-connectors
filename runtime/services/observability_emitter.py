from __future__ import annotations

from uuid import uuid4

from runtime.models.audit import AuditEvent


class ObservabilityEmitter:
    def __init__(self):
        self._events = []

    def emit(self, event_type, payload, severity='info', summary=None, correlation_id=None):
        event = AuditEvent(
            event_type=event_type,
            payload=payload,
            event_id=str(uuid4()),
            correlation_id=correlation_id,
            severity=severity,
            summary=summary or event_type,
        )
        self._events.append(event.to_dict())
        return self._events[-1]

    def list_events(self, tenant_id=None, run_id=None, event_type=None):
        results = []
        for event in self._events:
            payload = event.get('payload', {})
            if tenant_id and payload.get('tenant_id') != tenant_id:
                continue
            if run_id is not None and payload.get('run_id') != run_id:
                continue
            if event_type and event.get('event_type') != event_type:
                continue
            results.append(event)
        return results

    def summarize_run(self, run_id):
        events = self.list_events(run_id=run_id)
        return {
            'run_id': run_id,
            'event_count': len(events),
            'event_types': sorted({event['event_type'] for event in events}),
        }

    def describe(self):
        return {
            'events': len(self._events),
            'supports_filters': ['tenant_id', 'run_id', 'event_type'],
            'supports_summary': True,
        }

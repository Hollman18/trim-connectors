from __future__ import annotations


class RunTimelineService:
    def build(self, run_record: dict | None, events: list[dict], evidence: list[dict]):
        if not run_record:
            return None
        return {
            'run_id': run_record.get('run_id'),
            'status': run_record.get('status'),
            'outcome': run_record.get('outcome'),
            'event_count': len(events),
            'evidence_count': len(evidence),
            'event_types': [item.get('event_type') for item in events],
            'evidence_ids': [item.get('evidence_id') for item in evidence],
        }

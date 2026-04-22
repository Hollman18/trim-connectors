from __future__ import annotations


class OperabilitySummaryService:
    def summarize(self, run_summary: dict, edge_status: dict, readiness_sample: dict | None = None):
        return {
            'runs': run_summary,
            'edge_status': edge_status,
            'readiness_sample': readiness_sample or {},
            'support_flags': {
                'has_runs': bool(run_summary.get('count')),
                'edge_seen': bool(edge_status.get('last_seen_at')),
                'readiness_sample_available': bool(readiness_sample),
            },
        }

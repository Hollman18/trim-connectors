from __future__ import annotations


class RemoteDiagnosticsService:
    def build(self, identity: dict, mode: dict, profile: dict, host_readiness: dict, edge_status: dict, recent_events: list[dict]):
        return {
            'identity': identity,
            'mode': mode,
            'profile': profile,
            'host_readiness': host_readiness,
            'edge_status': edge_status,
            'recent_events': recent_events[-5:],
            'sanitized': True,
        }

from __future__ import annotations


class RemoteTroubleshootingService:
    def summarize(self, host_readiness: dict, edge_status: dict):
        flags = {
            'host_ready': host_readiness.get('status') == 'ready_local_remote',
            'edge_degraded': edge_status.get('lifecycle', {}).get('status') == 'degraded',
            'registration_ready': edge_status.get('registration_state') in {'registration_ready', 'registered', 'heartbeat_ready', 'config_applied'},
            'config_applied': edge_status.get('registration_state') == 'config_applied',
            'edge_seen': bool(edge_status.get('last_seen_at')),
        }
        reasons = []
        if not flags['host_ready']:
            reasons.append('host_not_ready')
        if flags['edge_degraded']:
            reasons.append('edge_degraded')
        if not flags['registration_ready']:
            reasons.append('registration_not_ready')
        return {
            'flags': flags,
            'reasons': reasons,
            'recommended_next_steps': self.recommend(flags),
        }

    def recommend(self, flags: dict):
        steps = []
        if not flags.get('host_ready'):
            steps.append('check_remote_host_readiness')
        if not flags.get('registration_ready'):
            steps.append('prepare_registration_payload')
        if not flags.get('config_applied'):
            steps.append('apply_edge_config')
        if flags.get('edge_degraded'):
            steps.append('inspect_recent_edge_events')
        return steps

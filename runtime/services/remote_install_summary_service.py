from __future__ import annotations


class RemoteInstallSummaryService:
    def build(self, profiles: list[dict], host_readiness: dict):
        return {
            'profile_count': len(profiles),
            'profile_names': [item['profile'] for item in profiles],
            'host_readiness_status': host_readiness.get('status'),
            'host_failed_checks': host_readiness.get('reasons', []),
            'recommended_next_steps': self.recommend(host_readiness),
        }

    def recommend(self, host_readiness: dict):
        status = host_readiness.get('status')
        if status == 'ready_local_remote':
            return ['prepare_edge_runtime', 'render_install_summary', 'verify_edge_runtime']
        if status == 'needs_operator_action':
            return ['bind_tenant_or_site', 'recheck_remote_host']
        return ['fix_host_readiness', 'rerun_remote_host_check']

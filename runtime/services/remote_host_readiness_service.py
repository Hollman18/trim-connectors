from __future__ import annotations

from runtime.config import RuntimeSettings
from runtime.models.host_readiness_result import HostReadinessResult
from runtime.services.runtime_mode_service import RuntimeModeService


class RemoteHostReadinessService:
    def __init__(self, settings: RuntimeSettings, mode_service: RuntimeModeService):
        self.settings = settings
        self.mode_service = mode_service

    def run(self):
        mode = self.mode_service.resolve_mode(self.settings.runtime_mode)
        checks = {
            'remote_mode_selected': mode in {'edge', 'remote_managed'},
            'base_dir_defined': bool(self.settings.base_dir),
            'node_id_defined': bool(self.settings.node_id),
            'http_binding_defined': bool(self.settings.http_host and self.settings.http_port),
            'tenant_or_site_present': bool(self.settings.default_tenant_id or self.settings.site_id),
            'paths_materialized': bool(self.settings.base_dir),
            'http_port_nonzero': bool(self.settings.http_port),
        }
        reasons = [key for key, value in checks.items() if not value]
        if checks['remote_mode_selected'] and checks['base_dir_defined'] and checks['node_id_defined'] and checks['http_binding_defined'] and checks['paths_materialized'] and checks['http_port_nonzero']:
            status = 'ready_local_remote' if checks['tenant_or_site_present'] else 'needs_operator_action'
        elif not checks['remote_mode_selected']:
            status = 'blocked_by_host'
        else:
            status = 'blocked_by_dependency'
        return HostReadinessResult(status=status, checks=checks, reasons=reasons)

    def summarize(self):
        result = self.run().to_dict()
        return {
            'status': result['status'],
            'failed_checks': result['reasons'],
            'passed_count': sum(1 for value in result['checks'].values() if value),
            'total_checks': len(result['checks']),
        }

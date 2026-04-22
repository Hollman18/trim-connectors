from __future__ import annotations

from runtime.models.readiness_result import ReadinessResult


class FamilyPreflightService:
    FAMILY_MAP = {
        'rest_api': 'api',
        'salesforce': 'api',
        'postgresql': 'database',
        'mssql': 'database',
        'opcua': 'ot',
        'modbus_tcp': 'ot',
        'mqtt': 'messaging',
        'rabbitmq': 'messaging',
    }

    FAMILY_CHECKS = {
        'api': {'dependency_ready': True, 'host_ready': True},
        'database': {'dependency_ready': True, 'host_ready': True},
        'ot': {'dependency_ready': True, 'host_ready': 'deployment-dependent'},
        'messaging': {'dependency_ready': True, 'host_ready': True},
        'unknown': {'dependency_ready': False, 'host_ready': False},
    }

    def run(self, connector_id: str):
        family = self.FAMILY_MAP.get(connector_id, 'unknown')
        checks = dict(self.FAMILY_CHECKS.get(family, self.FAMILY_CHECKS['unknown']))
        if checks['dependency_ready'] is True and checks['host_ready'] is True:
            status = 'ready_local'
        elif checks['dependency_ready'] is True:
            status = 'ready_with_dependencies'
        else:
            status = 'blocked_by_dependency'
        return ReadinessResult(
            connector_id=connector_id,
            status=status,
            checks={'family': family, **checks},
            reasons=[] if status != 'blocked_by_dependency' else ['family_dependency_gap'],
            evidence={'family': family},
        )

from __future__ import annotations

from runtime.models.readiness_result import ReadinessResult
from runtime.services.connector_capability_service import ConnectorCapabilityService
from runtime.services.family_preflight_service import FamilyPreflightService


class PreflightService:
    def __init__(self, capability_service: ConnectorCapabilityService | None = None, family_preflight_service: FamilyPreflightService | None = None):
        self.capability_service = capability_service or ConnectorCapabilityService()
        self.family_preflight_service = family_preflight_service or FamilyPreflightService()

    def run(self, connector_id: str, profile: str | None = None):
        capabilities = self.capability_service.describe_connector(connector_id)
        family_result = self.family_preflight_service.run(connector_id).to_dict()
        checks = {
            'connector_known': bool(capabilities),
            'supports_connection_test': capabilities.get('supports_connection_test', False),
            'supports_discover': capabilities.get('supports_discover', False),
            'family': family_result['checks'].get('family'),
            'family_dependency_ready': family_result['checks'].get('dependency_ready'),
            'family_host_ready': family_result['checks'].get('host_ready'),
        }
        if not checks['connector_known']:
            status = 'blocked_by_config'
            reasons = ['unknown_connector']
        elif family_result['status'] == 'ready_with_dependencies':
            status = 'ready_with_dependencies'
            reasons = []
        elif family_result['status'] == 'blocked_by_dependency':
            status = 'blocked_by_dependency'
            reasons = list(family_result['reasons'])
        else:
            status = 'ready_local'
            reasons = []
        return ReadinessResult(
            connector_id=connector_id,
            status=status,
            checks=checks,
            reasons=reasons,
            evidence={'capabilities': capabilities, 'family': family_result},
            profile=profile,
        )

from __future__ import annotations

import json
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.models.policy import PolicyDecision
from runtime.services.authorization_service import AuthorizationService


class PolicyGate:
    """Conservative runtime policy gate with external policy support."""

    ALLOWED = {'read', 'write', 'test', 'discover', 'connect', 'preflight'}
    HIGHER_RISK = {'write', 'connect', 'preflight'}

    def __init__(self, settings: RuntimeSettings | None = None, policy_path: str | None = None, authorization_service: AuthorizationService | None = None):
        self.settings = settings or RuntimeSettings()
        self.policy_path = Path(policy_path) if policy_path else self.settings.auth_policy_path
        self.authorization_service = authorization_service or AuthorizationService(settings=self.settings, policy_path=str(self.policy_path))

    def _load_policy(self):
        if not self.policy_path.exists():
            return {}
        return json.loads(self.policy_path.read_text())

    def describe(self):
        policy = self._load_policy()
        return {
            'policy_path': str(self.policy_path),
            'has_policy': bool(policy),
            'deny_connectors': len(policy.get('deny_connectors', [])),
            'deny_operations': len(policy.get('deny_operations', [])),
            'actors': len(policy.get('actors', {})),
            'roles': len(policy.get('roles', {})),
        }

    def evaluate(self, request):
        operation = getattr(request, 'operation', None)
        tenant_id = getattr(request, 'tenant_id', None)
        actor_id = getattr(request, 'actor_id', None)
        connector_id = getattr(request, 'connector_id', None)

        if operation not in self.ALLOWED:
            return PolicyDecision(False, ['operation-blocked-by-minimum-runtime-policy'], {'operation': operation, 'risk': 'blocked'})

        if operation in self.HIGHER_RISK and not tenant_id:
            return PolicyDecision(False, ['tenant-required-for-higher-risk-operation'], {'operation': operation, 'risk': 'higher', 'tenant_required': True})

        policy = self._load_policy()
        denied_connectors = set(policy.get('deny_connectors', []))
        if connector_id in denied_connectors:
            return PolicyDecision(False, ['connector-denied-by-policy'], {'connector_id': connector_id, 'policy_path': str(self.policy_path)})

        denied_operations = set(policy.get('deny_operations', []))
        if operation in denied_operations:
            return PolicyDecision(False, ['operation-denied-by-policy'], {'operation': operation, 'policy_path': str(self.policy_path)})

        authz = self.authorization_service.evaluate(actor_id, tenant_id, connector_id, operation)
        if not authz.allowed:
            return authz

        return PolicyDecision(
            True,
            ['operation-allowed-by-runtime-policy'],
            {
                'operation': operation,
                'tenant_id': tenant_id,
                'actor_id': actor_id,
                'connector_id': connector_id,
                'risk': 'higher' if operation in self.HIGHER_RISK else 'normal',
                'policy_path': str(self.policy_path),
            },
        )

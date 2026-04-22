from __future__ import annotations

import json
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.models.policy import PolicyDecision


class AuthorizationService:
    def __init__(self, settings: RuntimeSettings | None = None, policy_path: str | None = None):
        self.settings = settings or RuntimeSettings()
        self.policy_path = Path(policy_path) if policy_path else self.settings.auth_policy_path

    def _load_policy(self):
        if not self.policy_path.exists():
            return {}
        return json.loads(self.policy_path.read_text())

    def evaluate(self, actor_id: str | None, tenant_id: str | None, connector_id: str | None, operation: str | None):
        policy = self._load_policy()
        roles = policy.get('roles', {})
        actors = policy.get('actors', {})
        actor_cfg = actors.get(actor_id, {}) if actor_id else {}

        actor_roles = actor_cfg.get('roles', [])
        allow_ops = set(actor_cfg.get('allow_operations', []))
        deny_ops = set(actor_cfg.get('deny_operations', []))
        allow_connectors = set(actor_cfg.get('allow_connectors', []))
        deny_connectors = set(actor_cfg.get('deny_connectors', []))
        allow_tenants = set(actor_cfg.get('allow_tenants', []))
        deny_tenants = set(actor_cfg.get('deny_tenants', []))

        for role_name in actor_roles:
            role_cfg = roles.get(role_name, {})
            allow_ops.update(role_cfg.get('allow_operations', []))
            deny_ops.update(role_cfg.get('deny_operations', []))
            allow_connectors.update(role_cfg.get('allow_connectors', []))
            deny_connectors.update(role_cfg.get('deny_connectors', []))
            allow_tenants.update(role_cfg.get('allow_tenants', []))
            deny_tenants.update(role_cfg.get('deny_tenants', []))

        if tenant_id and deny_tenants and tenant_id in deny_tenants:
            return PolicyDecision(False, ['tenant-denied-by-authorization'], {'actor_id': actor_id, 'tenant_id': tenant_id})
        if connector_id and deny_connectors and connector_id in deny_connectors:
            return PolicyDecision(False, ['connector-denied-by-authorization'], {'actor_id': actor_id, 'connector_id': connector_id})
        if operation and deny_ops and operation in deny_ops:
            return PolicyDecision(False, ['operation-denied-by-authorization'], {'actor_id': actor_id, 'operation': operation})
        if tenant_id and allow_tenants and tenant_id not in allow_tenants:
            return PolicyDecision(False, ['tenant-not-allowlisted'], {'actor_id': actor_id, 'tenant_id': tenant_id})
        if connector_id and allow_connectors and connector_id not in allow_connectors:
            return PolicyDecision(False, ['connector-not-allowlisted'], {'actor_id': actor_id, 'connector_id': connector_id})
        if operation and allow_ops and operation not in allow_ops:
            return PolicyDecision(False, ['operation-not-allowlisted'], {'actor_id': actor_id, 'operation': operation})
        if not actor_id and not actor_cfg and not actor_roles and not allow_ops and not deny_ops and not allow_connectors and not deny_connectors and not allow_tenants and not deny_tenants:
            return PolicyDecision(True, ['authorization-allowed-default-open'], {'actor_id': actor_id, 'tenant_id': tenant_id, 'connector_id': connector_id, 'operation': operation, 'policy_path': str(self.policy_path)})
        return PolicyDecision(True, ['authorization-allowed'], {'actor_id': actor_id, 'tenant_id': tenant_id, 'connector_id': connector_id, 'operation': operation, 'policy_path': str(self.policy_path)})

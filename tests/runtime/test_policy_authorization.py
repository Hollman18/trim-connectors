import json
import tempfile
import unittest
from pathlib import Path

from runtime.config import RuntimeSettings
from runtime.services.authorization_service import AuthorizationService
from runtime.services.policy_gate import PolicyGate
from runtime.models.request import ExecutionRequest


class RuntimeAuthorizationTests(unittest.TestCase):
    def test_authorization_service_role_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            settings.auth_policy_path.parent.mkdir(parents=True, exist_ok=True)
            settings.auth_policy_path.write_text(json.dumps({
                'roles': {'reader': {'allow_operations': ['read'], 'allow_connectors': ['rest_api']}},
                'actors': {'alice': {'roles': ['reader']}},
            }))
            authz = AuthorizationService(settings=settings)
            allowed = authz.evaluate('alice', 't1', 'rest_api', 'read')
            blocked = authz.evaluate('alice', 't1', 'rest_api', 'discover')
            self.assertTrue(allowed.allowed)
            self.assertFalse(blocked.allowed)

    def test_policy_gate_uses_authorization_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            settings.auth_policy_path.parent.mkdir(parents=True, exist_ok=True)
            settings.auth_policy_path.write_text(json.dumps({
                'roles': {'reader': {'allow_operations': ['read']}},
                'actors': {'alice': {'roles': ['reader']}},
            }))
            gate = PolicyGate(settings=settings)
            decision = gate.evaluate(ExecutionRequest(connector_id='rest_api', operation='discover', tenant_id='t1', actor_id='alice'))
            self.assertFalse(decision.allowed)

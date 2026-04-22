import json
import tempfile
import unittest
from pathlib import Path

from runtime.api.app import create_app
from runtime.api.http_server import RuntimeRequestHandler
from runtime.config import RuntimeSettings
from runtime.models.request import ExecutionRequest
from runtime.services.auth_gate import AuthGate
from runtime.services.execution_dispatcher import ExecutionDispatcher
from runtime.services.policy_gate import PolicyGate
from runtime.services.result_mapper import ResultMapper
from runtime.services.tenant_connection_resolver import TenantConnectionResolver
from runtime.storage.connection_store import ConnectionStore
from runtime.storage.evidence_store import EvidenceStore
from runtime.storage.run_store import RunStore
from runtime.storage.state_store import StateStore


class RuntimeMinimumTests(unittest.TestCase):
    def test_connection_store_save_list_and_describe(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            store = ConnectionStore(settings=settings)
            saved = store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'name': 'main', 'config': {'base_url': 'https://api.example.com'}})
            self.assertEqual(saved['name'], 'main')
            self.assertEqual(store.describe()['count'], 1)

    def test_tenant_connection_resolver_uses_connection_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            store = ConnectionStore(settings=settings)
            store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'name': 'main', 'environment': 'prod', 'auth_mode': 'bearer', 'tags': ['api'], 'config': {'base_url': 'https://api.example.com'}})
            resolver = TenantConnectionResolver(settings=settings, connection_store=store)
            resolved = resolver.resolve('t1', 'main')
            self.assertEqual(resolved['_connection_meta']['environment'], 'prod')

    def test_dispatcher_records_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            dispatcher = ExecutionDispatcher(settings=settings)
            result = dispatcher.execute(ExecutionRequest(connector_id='rest_api', operation='write', tenant_id='t1'))
            runtime = result.metadata['runtime']
            self.assertIn('run_id', runtime)
            self.assertIn('evidence_id', runtime)
            evidence_items = dispatcher.evidence_store.list_evidence(tenant_id='t1', run_id=runtime['run_id'])
            self.assertEqual(len(evidence_items), 1)

    def test_run_store_adds_timestamps_and_can_update_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(settings=RuntimeSettings(base_dir=Path(tmp)))
            saved = store.save({'tenant_id': 'a', 'status': 'ok'})
            updated = store.update_status(saved['run_id'], 'completed')
            self.assertEqual(updated['status'], 'completed')

    def test_evidence_store_filters_and_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = EvidenceStore(settings=RuntimeSettings(base_dir=Path(tmp)))
            saved = store.save({'tenant_id': 'a', 'run_id': 1, 'status': 'ok'})
            store.save({'tenant_id': 'b', 'run_id': 2, 'status': 'error'})
            self.assertEqual(len(store.list_evidence(tenant_id='a')), 1)
            self.assertEqual(store.get(saved['evidence_id'])['status'], 'ok')
            self.assertEqual(len(store.list_evidence(status='error')), 1)

    def test_state_store_roundtrip_value_wrapper(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(settings=RuntimeSettings(base_dir=Path(tmp)))
            store.set('x', 1)
            self.assertEqual(store.get('x'), 1)

    def test_auth_gate_uses_token_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            settings.auth_tokens_path.parent.mkdir(parents=True, exist_ok=True)
            settings.auth_tokens_path.write_text(json.dumps({'token_map': {'abc': {'actor_id': 'alice'}}}))
            gate = AuthGate(settings=settings)
            auth = gate.authenticate('abc')
            self.assertTrue(auth['allowed'])
            self.assertEqual(auth['actor_id'], 'alice')

    def test_policy_gate_denies_by_external_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            settings.auth_policy_path.parent.mkdir(parents=True, exist_ok=True)
            settings.auth_policy_path.write_text(json.dumps({'deny_connectors': ['rest_api']}))
            gate = PolicyGate(settings=settings)
            decision = gate.evaluate(ExecutionRequest(connector_id='rest_api', operation='read', tenant_id='t1'))
            self.assertFalse(decision.allowed)

    def test_result_mapper_supports_list(self):
        result = ResultMapper().map_result([{'id': 1}])
        self.assertEqual(result.status, 'ok')

    def test_health_surfaces_evidence_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            app = create_app(settings=settings)
            health = app['routes']['/health']()
            self.assertIn('evidence', health['stores'])

    def test_app_exposes_evidence_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            app = create_app(settings=settings)
            result = app['routes']['/execute']({'connector_id': 'rest_api', 'operation': 'write', 'tenant_id': 't1'})
            evidence_id = result['metadata']['runtime']['evidence_id']
            items = app['routes']['/evidence'](tenant_id='t1')
            detail = app['routes']['/evidence/detail'](evidence_id)
            self.assertGreaterEqual(len(items['data']['items']), 1)
            self.assertEqual(detail['data']['evidence_id'], evidence_id)

    def test_events_route_supports_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            app = create_app(settings=settings)
            app['routes']['/execute']({'connector_id': 'rest_api', 'operation': 'write', 'tenant_id': 't1'})
            items = app['routes']['/events'](tenant_id='t1', event_type='runtime.policy.evaluated')
            self.assertGreaterEqual(len(items['data']['items']), 1)

    def test_http_handler_describes_surface(self):
        desc = RuntimeRequestHandler.describe_http_surface()
        self.assertIn('/evidence', desc['get_routes'])
        self.assertIn('/evidence/detail', desc['get_routes'])

    def test_run_store_summary_and_status_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunStore(settings=RuntimeSettings(base_dir=Path(tmp)))
            store.save({'tenant_id': 'a', 'status': 'running'})
            store.save({'tenant_id': 'a', 'status': 'failed'})
            self.assertEqual(len(store.list_runs(tenant_id='a', status='failed')), 1)
            self.assertEqual(store.summarize('a')['count'], 2)

    def test_connection_store_update_and_mark_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ConnectionStore(settings=RuntimeSettings(base_dir=Path(tmp)))
            store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'name': 'main', 'config': {'base_url': 'https://api.example.com'}})
            store.mark_preflight('t1', 'main', {'status': 'ok'})
            item = store.get_by_name('t1', 'main')
            self.assertEqual(item['status'], 'ready')
            self.assertEqual(item['last_preflight']['status'], 'ok')


class RuntimeOLA1ExtraTests(unittest.TestCase):
    def test_blocked_execution_creates_run_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            settings.auth_policy_path.parent.mkdir(parents=True, exist_ok=True)
            settings.auth_policy_path.write_text(json.dumps({'deny_connectors': ['rest_api']}))
            dispatcher = ExecutionDispatcher(settings=settings)
            result = dispatcher.execute(ExecutionRequest(connector_id='rest_api', operation='read', tenant_id='t1'))
            self.assertEqual(result.status, 'blocked')
            runtime = result.metadata['runtime']
            self.assertIn('run_id', runtime)
            self.assertIn('evidence_id', runtime)

    def test_connection_archive_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = RuntimeSettings(base_dir=Path(tmp))
            store = ConnectionStore(settings=settings)
            store.save({'tenant_id': 't1', 'connector_id': 'rest_api', 'name': 'main', 'config': {'base_url': 'https://api.example.com'}})
            app = create_app(settings=settings)
            payload = app['routes']['/connections/archive'](tenant_id='t1', name='main')
            self.assertEqual(payload['data']['connection']['status'], 'archived')


if __name__ == '__main__':
    unittest.main()

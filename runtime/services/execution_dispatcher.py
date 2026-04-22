from __future__ import annotations

from runtime.adapters.connector_runner import ConnectorRunner
from runtime.config import RuntimeSettings
from runtime.models.result import ExecutionResult
from runtime.services.observability_emitter import ObservabilityEmitter
from runtime.services.policy_gate import PolicyGate
from runtime.storage.evidence_store import EvidenceStore
from runtime.storage.run_store import RunStore


class ExecutionDispatcher:
    def __init__(self, settings: RuntimeSettings | None = None, policy_gate: PolicyGate | None = None, run_store: RunStore | None = None, evidence_store: EvidenceStore | None = None, observability: ObservabilityEmitter | None = None):
        self.settings = settings or RuntimeSettings()
        self.policy_gate = policy_gate or PolicyGate(settings=self.settings)
        self.run_store = run_store or RunStore(settings=self.settings)
        self.evidence_store = evidence_store or EvidenceStore(settings=self.settings)
        self.observability = observability or ObservabilityEmitter()
        self.runner = ConnectorRunner()

    def execute(self, request):
        self.observability.emit('runtime.request.received', {
            'tenant_id': request.tenant_id,
            'actor_id': request.actor_id,
            'connector_id': request.connector_id,
            'operation': request.operation,
        }, summary='request received')

        decision = self.policy_gate.evaluate(request)
        self.observability.emit('runtime.policy.evaluated', {
            'tenant_id': request.tenant_id,
            'actor_id': request.actor_id,
            'connector_id': request.connector_id,
            'operation': request.operation,
            'allowed': decision.allowed,
            'reasons': decision.reasons,
        }, severity='warning' if not decision.allowed else 'info', summary='policy evaluated')

        if not decision.allowed:
            self.observability.emit('runtime.execution.blocked', {
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'reasons': decision.reasons,
            }, severity='warning', summary='execution blocked')
            run_record = self.run_store.save({
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'status': 'blocked',
                'outcome': 'blocked',
            })
            evidence = self.evidence_store.save({
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'run_id': run_record['run_id'],
                'outcome': 'blocked',
                'status': 'recorded',
                'summary': ';'.join(decision.reasons),
                'promotion_hint': 'blocked_by_policy',
            })
            result = ExecutionResult(status='blocked', records=[], metadata={'policy': decision.metadata, 'runtime': {'run_id': run_record['run_id'], 'evidence_id': evidence['evidence_id'], 'outcome': 'blocked'}}, errors=[{'reason': reason} for reason in decision.reasons])
            result.set_outcome('blocked')
            return result

        run_record = self.run_store.save({'tenant_id': request.tenant_id, 'actor_id': request.actor_id, 'connector_id': request.connector_id, 'operation': request.operation, 'status': 'running', 'outcome': 'running'})

        try:
            records, metadata = self.runner.run(request.connector_id, request.operation, request.query or {})
            result = ExecutionResult(status='ok', records=records, metadata=metadata, errors=[])
            result.set_outcome('success')
            evidence = self.evidence_store.save({
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'run_id': run_record['run_id'],
                'outcome': result.outcome,
                'status': 'recorded',
                'summary': f"{request.connector_id}:{request.operation}",
            })
            self.run_store.update_status(run_record['run_id'], 'completed', outcome=result.outcome)
            self.observability.emit('runtime.execution.completed', {
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'run_id': run_record['run_id'],
                'evidence_id': evidence['evidence_id'],
            }, summary='execution completed', correlation_id=str(run_record['run_id']))
            result.metadata.setdefault('runtime', {})
            result.metadata['runtime'].update({'run_id': run_record['run_id'], 'evidence_id': evidence['evidence_id'], 'outcome': result.outcome})
            return result
        except Exception as exc:
            self.run_store.update_status(run_record['run_id'], 'failed', outcome='failed')
            evidence = self.evidence_store.save({
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'run_id': run_record['run_id'],
                'outcome': 'failed',
                'status': 'recorded',
                'summary': str(exc),
                'promotion_hint': 'investigate_before_promotion',
            })
            self.observability.emit('runtime.execution.failed', {
                'tenant_id': request.tenant_id,
                'actor_id': request.actor_id,
                'connector_id': request.connector_id,
                'operation': request.operation,
                'run_id': run_record['run_id'],
                'evidence_id': evidence['evidence_id'],
                'error': str(exc),
            }, severity='error', summary='execution failed', correlation_id=str(run_record['run_id']))
            result = ExecutionResult(status='failed', records=[], metadata={'runtime': {'run_id': run_record['run_id'], 'evidence_id': evidence['evidence_id'], 'outcome': 'failed'}}, errors=[{'reason': str(exc)}])
            result.set_outcome('failed')
            return result

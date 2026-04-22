from runtime.config import RuntimeSettings
from runtime.models.request import ExecutionRequest
from runtime.models.result_envelope import ResultEnvelope
from runtime.services.auth_gate import AuthGate
from runtime.services.connection_preflight_service import ConnectionPreflightService
from runtime.services.connection_service import ConnectionService
from runtime.services.connector_capability_service import ConnectorCapabilityService
from runtime.services.deployment_profile_service import DeploymentProfileService
from runtime.services.deployment_summary_service import DeploymentSummaryService
from runtime.services.diagnostics_service import DiagnosticsService
from runtime.services.edge_config_service import EdgeConfigService
from runtime.services.edge_registration_service import EdgeRegistrationService
from runtime.services.execution_dispatcher import ExecutionDispatcher
from runtime.services.family_preflight_service import FamilyPreflightService
from runtime.services.node_identity_service import NodeIdentityService
from runtime.services.operability_summary_service import OperabilitySummaryService
from runtime.services.policy_gate import PolicyGate
from runtime.services.post_install_check_service import PostInstallCheckService
from runtime.services.preflight_service import PreflightService
from runtime.services.readiness_gating_service import ReadinessGatingService
from runtime.services.readiness_reporting_service import ReadinessReportingService
from runtime.services.readiness_runner_service import ReadinessRunnerService
from runtime.services.remote_diagnostics_service import RemoteDiagnosticsService
from runtime.services.remote_host_readiness_service import RemoteHostReadinessService
from runtime.services.remote_operation_boundary_service import RemoteOperationBoundaryService
from runtime.services.remote_troubleshooting_service import RemoteTroubleshootingService
from runtime.services.run_timeline_service import RunTimelineService
from runtime.services.runtime_mode_service import RuntimeModeService
from runtime.services.runtime_profile_service import RuntimeProfileService
from runtime.storage.connection_store import ConnectionStore
from runtime.storage.evidence_store import EvidenceStore
from runtime.storage.state_store import StateStore


def create_app(settings: RuntimeSettings | None = None):
    settings = settings or RuntimeSettings()
    mode_service = RuntimeModeService(settings=settings)
    node_identity_service = NodeIdentityService(settings=settings, mode_service=mode_service)
    runtime_profile_service = RuntimeProfileService(settings=settings, mode_service=mode_service)
    edge_config_service = EdgeConfigService(settings=settings, profile_service=runtime_profile_service)
    edge_registration = EdgeRegistrationService(node_identity_service=node_identity_service, mode_service=mode_service, edge_config_service=edge_config_service)
    remote_boundary = RemoteOperationBoundaryService()
    policy_gate = PolicyGate(settings=settings)
    evidence_store = EvidenceStore(settings=settings)
    dispatcher = ExecutionDispatcher(settings=settings, policy_gate=policy_gate, evidence_store=evidence_store)
    auth_gate = AuthGate(settings=settings)
    connection_store = ConnectionStore(settings=settings)
    connection_service = ConnectionService(connection_store)
    connection_preflight = ConnectionPreflightService()
    capability_service = ConnectorCapabilityService()
    family_preflight_service = FamilyPreflightService()
    preflight_service = PreflightService(capability_service=capability_service, family_preflight_service=family_preflight_service)
    readiness_gating = ReadinessGatingService()
    readiness_runner = ReadinessRunnerService(preflight_service=preflight_service, gating_service=readiness_gating, evidence_store=evidence_store)
    readiness_reporting = ReadinessReportingService()
    diagnostics_service = DiagnosticsService(settings=settings, mode_service=mode_service, node_identity_service=node_identity_service)
    remote_diagnostics_service = RemoteDiagnosticsService()
    remote_troubleshooting_service = RemoteTroubleshootingService()
    remote_host_readiness_service = RemoteHostReadinessService(settings=settings, mode_service=mode_service)
    run_timeline_service = RunTimelineService()
    operability_summary_service = OperabilitySummaryService()
    deployment_profile_service = DeploymentProfileService()
    deployment_summary_service = DeploymentSummaryService()
    post_install_check_service = PostInstallCheckService(settings=settings)
    state_store = StateStore(settings=settings)

    def health():
        return {
            'status': 'ok',
            'service': 'trim-connectors-runtime-minimum',
            'auth': auth_gate.describe(),
            'policy': policy_gate.describe(),
            'settings': settings.describe(),
            'mode': mode_service.describe(),
            'identity': node_identity_service.get_identity().to_dict(),
            'profile': runtime_profile_service.describe(),
            'edge_status': edge_registration.status_summary(),
            'stores': {
                'connections': connection_store.describe(),
                'runs': dispatcher.run_store.describe(),
                'evidence': evidence_store.describe(),
                'state': state_store.describe(),
            },
            'observability': dispatcher.observability.describe(),
            'run_summary': dispatcher.run_store.summarize(),
        }

    def execute(payload):
        auth = auth_gate.authenticate(payload.get('auth_token'))
        request = ExecutionRequest(
            connector_id=payload['connector_id'],
            operation=payload['operation'],
            query=payload.get('query', {}),
            connection_ref=payload.get('connection_ref'),
            tenant_id=payload.get('tenant_id'),
            actor_id=payload.get('actor_id') or auth.get('actor_id'),
            auth_token=payload.get('auth_token'),
        )
        remote_guard = remote_boundary.evaluate(request.operation, settings.runtime_mode)
        if remote_guard['status'] == 'blocked':
            return ResultEnvelope(status='blocked', data={'records': []}, errors=[{'reason': 'blocked_by_remote_boundary'}], metadata={'runtime': {'remote_boundary': remote_guard}}).to_dict()
        if remote_guard['status'] == 'approval_required':
            return ResultEnvelope(status='approval_required', data={'records': []}, errors=[], metadata={'runtime': {'remote_boundary': remote_guard}}).to_dict()
        if not auth['allowed']:
            return ResultEnvelope(
                status='unauthorized',
                data={'records': []},
                errors=[{'reason': 'unauthorized'}],
                metadata={'runtime': {'tenant_id': request.tenant_id, 'actor_id': request.actor_id, 'auth': auth}},
            ).to_dict()
        result = dispatcher.execute(request).to_dict()
        result.setdefault('metadata', {})
        result['metadata'].setdefault('runtime', {})
        result['metadata']['runtime']['auth'] = auth
        result['metadata']['runtime']['capabilities'] = capability_service.describe_connector(request.connector_id)
        result['metadata']['runtime']['remote_boundary'] = remote_guard
        return ResultEnvelope(status=result['status'], data={'records': result.get('records', [])}, errors=result.get('errors', []), metadata=result.get('metadata', {})).to_dict()

    def runs(tenant_id=None, limit=None, status=None):
        return ResultEnvelope(status='ok', data={'items': dispatcher.run_store.list_runs(tenant_id=tenant_id, limit=limit, status=status), 'summary': dispatcher.run_store.summarize(tenant_id=tenant_id)}, metadata={}).to_dict()

    def run_detail(run_id):
        record = dispatcher.run_store.get(run_id)
        if not record:
            return None
        events = dispatcher.observability.list_events(run_id=run_id)
        evidence = evidence_store.list_evidence(run_id=run_id)
        return ResultEnvelope(status='ok', data={'run': record, 'summary': dispatcher.observability.summarize_run(run_id), 'timeline': run_timeline_service.build(record, events, evidence)}, metadata={}).to_dict()

    def events(tenant_id=None, run_id=None, event_type=None):
        items = dispatcher.observability.list_events(tenant_id=tenant_id, run_id=run_id, event_type=event_type)
        return ResultEnvelope(status='ok', data={'items': items, 'count': len(items)}, metadata={}).to_dict()

    def diagnostics():
        return ResultEnvelope(status='ok', data=diagnostics_service.bundle(policy_summary=policy_gate.describe(), store_summary={
            'connections': connection_store.describe(),
            'runs': dispatcher.run_store.describe(),
            'evidence': evidence_store.describe(),
            'state': state_store.describe(),
        }, observability_summary=dispatcher.observability.describe()), metadata={}).to_dict()

    def remote_diagnostics():
        return ResultEnvelope(status='ok', data=remote_diagnostics_service.build(
            identity=node_identity_service.get_identity().to_dict(),
            mode=mode_service.describe(),
            profile=runtime_profile_service.describe(),
            host_readiness=remote_host_readiness_service.run().to_dict(),
            edge_status=edge_registration.status_summary(),
            recent_events=edge_registration.list_events(),
        ), metadata={}).to_dict()

    def remote_troubleshooting():
        host_readiness = remote_host_readiness_service.run().to_dict()
        edge_status = edge_registration.status_summary()
        return ResultEnvelope(status='ok', data=remote_troubleshooting_service.summarize(host_readiness, edge_status), metadata={}).to_dict()

    def operability_summary():
        readiness_sample = readiness_reporting.summarize([
            readiness_runner.run_connector(connector_id='rest_api', tenant_id=settings.default_tenant_id, profile='default')
        ])
        return ResultEnvelope(status='ok', data=operability_summary_service.summarize(dispatcher.run_store.summarize(), edge_registration.status_summary(), readiness_sample=readiness_sample), metadata={}).to_dict()

    def deployment_profiles():
        return ResultEnvelope(status='ok', data={'items': deployment_profile_service.list_profiles()}, metadata={}).to_dict()

    def post_install_checks():
        return ResultEnvelope(status='ok', data=post_install_check_service.run(), metadata={}).to_dict()

    def deployment_summary():
        profiles = deployment_profile_service.list_profiles()
        checks = post_install_check_service.run()
        return ResultEnvelope(status='ok', data=deployment_summary_service.summarize(profiles, checks), metadata={}).to_dict()

    def connections(tenant_id=None, connector_id=None, status=None):
        items = connection_service.list_connections(tenant_id=tenant_id, connector_id=connector_id, status=status)
        return ResultEnvelope(status='ok', data={'items': items, 'count': len(items)}, metadata={}).to_dict()

    def connection_detail(tenant_id=None, name=None):
        record = connection_service.get_connection(tenant_id, name)
        if not record:
            return None
        return ResultEnvelope(status='ok', data={'connection': record, 'capabilities': capability_service.describe_connector(record.get('connector_id'))}, metadata={}).to_dict()

    def connection_preflight_route(tenant_id=None, name=None):
        record = connection_service.get_connection(tenant_id, name)
        preflight = connection_preflight.evaluate(record)
        if record:
            connection_store.mark_preflight(tenant_id, name, preflight)
            preflight['capabilities'] = capability_service.describe_connector(record.get('connector_id'))
        return ResultEnvelope(status='ok', data=preflight, metadata={}).to_dict()

    def connection_archive_route(tenant_id=None, name=None):
        record = connection_service.archive_connection(tenant_id, name)
        if not record:
            return None
        return ResultEnvelope(status='ok', data={'connection': record}, metadata={}).to_dict()

    def evidence(tenant_id=None, run_id=None, status=None):
        items = evidence_store.list_evidence(tenant_id=tenant_id, run_id=run_id, status=status)
        return ResultEnvelope(status='ok', data={'items': items, 'count': len(items)}, metadata={}).to_dict()

    def evidence_detail(evidence_id):
        record = evidence_store.get(evidence_id)
        if not record:
            return None
        return ResultEnvelope(status='ok', data=record, metadata={}).to_dict()

    def readiness_run(connector_id=None, tenant_id=None, profile=None):
        if not connector_id:
            return ResultEnvelope(status='error', data={}, errors=[{'reason': 'connector_id_required'}], metadata={}).to_dict()
        result = readiness_runner.run_connector(connector_id=connector_id, tenant_id=tenant_id, profile=profile)
        return ResultEnvelope(status='ok', data=result, metadata={}).to_dict()

    def readiness_summary(connector_id=None, tenant_id=None, profile=None):
        if not connector_id:
            return ResultEnvelope(status='error', data={}, errors=[{'reason': 'connector_id_required'}], metadata={}).to_dict()
        result = readiness_runner.run_connector(connector_id=connector_id, tenant_id=tenant_id, profile=profile)
        return ResultEnvelope(status='ok', data=readiness_reporting.summarize([result]), metadata={}).to_dict()

    def edge_identity():
        return ResultEnvelope(status='ok', data=node_identity_service.get_identity().to_dict(), metadata={}).to_dict()

    def edge_profile():
        return ResultEnvelope(status='ok', data=runtime_profile_service.describe(), metadata={}).to_dict()

    def edge_config_snapshot():
        return ResultEnvelope(status='ok', data=edge_config_service.config_snapshot(), metadata={}).to_dict()

    def edge_registration_payload():
        return ResultEnvelope(status='ok', data=edge_registration.registration_payload(), metadata={}).to_dict()

    def edge_heartbeat_payload():
        return ResultEnvelope(status='ok', data=edge_registration.heartbeat_payload(), metadata={}).to_dict()

    def edge_config_payload():
        return ResultEnvelope(status='ok', data=edge_registration.config_payload(), metadata={}).to_dict()

    def edge_apply_config():
        return ResultEnvelope(status='ok', data=edge_registration.apply_payload({'refresh': True, 'mode': settings.runtime_mode}), metadata={}).to_dict()

    def edge_status():
        return ResultEnvelope(status='ok', data=edge_registration.status_summary(), metadata={}).to_dict()

    def edge_events():
        items = edge_registration.list_events()
        return ResultEnvelope(status='ok', data={'items': items, 'count': len(items)}, metadata={}).to_dict()

    return {
        'status': 'runtime-api-minimum',
        'routes': {
            '/health': health,
            '/execute': execute,
            '/runs': runs,
            '/run': run_detail,
            '/events': events,
            '/diagnostics': diagnostics,
            '/edge/diagnostics': remote_diagnostics,
            '/edge/troubleshooting': remote_troubleshooting,
            '/operability/summary': operability_summary,
            '/deployment/profiles': deployment_profiles,
            '/deployment/post-install-checks': post_install_checks,
            '/deployment/summary': deployment_summary,
            '/connections': connections,
            '/connections/detail': connection_detail,
            '/connections/preflight': connection_preflight_route,
            '/connections/archive': connection_archive_route,
            '/evidence': evidence,
            '/evidence/detail': evidence_detail,
            '/readiness/run': readiness_run,
            '/readiness/summary': readiness_summary,
            '/edge/identity': edge_identity,
            '/edge/profile': edge_profile,
            '/edge/config': edge_config_snapshot,
            '/edge/register': edge_registration_payload,
            '/edge/heartbeat': edge_heartbeat_payload,
            '/edge/config/payload': edge_config_payload,
            '/edge/config/apply': edge_apply_config,
            '/edge/status': edge_status,
            '/edge/events': edge_events,
        },
    }

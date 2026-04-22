from __future__ import annotations

from runtime.services.preflight_service import PreflightService
from runtime.services.readiness_gating_service import ReadinessGatingService
from runtime.storage.evidence_store import EvidenceStore


class ReadinessRunnerService:
    def __init__(self, preflight_service: PreflightService, gating_service: ReadinessGatingService, evidence_store: EvidenceStore):
        self.preflight_service = preflight_service
        self.gating_service = gating_service
        self.evidence_store = evidence_store

    def run_connector(self, connector_id: str, tenant_id: str | None = None, profile: str | None = None):
        preflight = self.preflight_service.run(connector_id, profile=profile).to_dict()
        readiness_status = self.gating_service.classify(preflight)
        evidence = self.evidence_store.save({
            'tenant_id': tenant_id,
            'connector_id': connector_id,
            'operation': 'readiness',
            'run_id': 0,
            'outcome': readiness_status,
            'status': 'recorded',
            'evidence_type': 'readiness',
            'summary': f'{connector_id}:{readiness_status}',
        })
        return {
            'connector_id': connector_id,
            'status': readiness_status,
            'preflight': preflight,
            'evidence_id': evidence['evidence_id'],
        }

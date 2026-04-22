from dataclasses import dataclass
from typing import Optional


@dataclass
class EvidenceRecord:
    evidence_id: int
    tenant_id: Optional[str]
    actor_id: Optional[str]
    connector_id: str
    operation: str
    run_id: int
    outcome: str
    status: str
    evidence_type: Optional[str] = None
    evidence_source: Optional[str] = None
    validation_scope: Optional[str] = None
    environment: Optional[str] = None
    promotion_hint: Optional[str] = None
    summary: Optional[str] = None
    created_at: str = ''
    updated_at: str = ''

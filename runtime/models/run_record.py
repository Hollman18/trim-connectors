from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RunRecord:
    run_id: int
    tenant_id: Optional[str]
    actor_id: Optional[str]
    connector_id: str
    operation: str
    status: str
    outcome: str
    created_at: str
    updated_at: str

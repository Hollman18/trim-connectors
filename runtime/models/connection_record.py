from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ConnectionRecord:
    connection_id: int
    tenant_id: Optional[str]
    connector_id: str
    name: str
    config: Dict
    environment: Optional[str] = None
    auth_mode: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

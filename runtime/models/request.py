from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class ExecutionRequest:
    connector_id: str
    operation: str
    query: Dict[str, Any] = field(default_factory=dict)
    connection_ref: Optional[str] = None
    tenant_id: Optional[str] = None
    actor_id: Optional[str] = None
    auth_token: Optional[str] = None

    def validate(self) -> None:
        if not self.connector_id:
            raise ValueError("connector_id is required")
        if not self.operation:
            raise ValueError("operation is required")
        if not isinstance(self.query, dict):
            raise TypeError("query must be a dict")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "connector_id": self.connector_id,
            "operation": self.operation,
            "query": self.query,
            "connection_ref": self.connection_ref,
            "tenant_id": self.tenant_id,
            "actor_id": self.actor_id,
            "auth_token": '<redacted>' if self.auth_token else None,
        }

from dataclasses import dataclass
from typing import Optional


@dataclass
class RemoteNodeStatus:
    node_id: str
    status: str
    last_seen_at: Optional[str] = None
    last_registration_at: Optional[str] = None
    last_config_apply_at: Optional[str] = None
    status_reason: Optional[str] = None

    def to_dict(self):
        return {
            'node_id': self.node_id,
            'status': self.status,
            'last_seen_at': self.last_seen_at,
            'last_registration_at': self.last_registration_at,
            'last_config_apply_at': self.last_config_apply_at,
            'status_reason': self.status_reason,
        }

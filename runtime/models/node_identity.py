from dataclasses import dataclass
from typing import Optional


@dataclass
class NodeIdentity:
    node_id: str
    tenant_id: Optional[str] = None
    site_id: Optional[str] = None
    mode: str = 'local'
    runtime_id: Optional[str] = None

    def to_dict(self):
        return {
            'node_id': self.node_id,
            'tenant_id': self.tenant_id,
            'site_id': self.site_id,
            'mode': self.mode,
            'runtime_id': self.runtime_id,
        }

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class RuntimeProfile:
    profile_name: str
    mode: str
    config_layers: List[str] = field(default_factory=list)
    secret_refs: Dict[str, str] = field(default_factory=dict)
    tenant_id: Optional[str] = None
    site_id: Optional[str] = None

    def to_dict(self):
        return {
            'profile_name': self.profile_name,
            'mode': self.mode,
            'config_layers': list(self.config_layers),
            'secret_refs': dict(self.secret_refs),
            'tenant_id': self.tenant_id,
            'site_id': self.site_id,
        }

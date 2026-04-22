from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class RemoteConfigPayload:
    mode: str
    config_layers: List[str] = field(default_factory=list)
    secret_refs: Dict[str, str] = field(default_factory=dict)
    values: Dict = field(default_factory=dict)

    def to_dict(self):
        return {
            'mode': self.mode,
            'config_layers': list(self.config_layers),
            'secret_refs': dict(self.secret_refs),
            'values': dict(self.values),
        }

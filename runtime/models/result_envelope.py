from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class ResultEnvelope:
    status: str
    data: Any = None
    errors: List[Dict] = field(default_factory=list)
    metadata: Dict = field(default_factory=dict)

    def to_dict(self):
        return {
            'status': self.status,
            'data': self.data,
            'errors': self.errors,
            'metadata': self.metadata,
        }

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class HostReadinessResult:
    status: str
    checks: Dict = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)

    def to_dict(self):
        return {
            'status': self.status,
            'checks': dict(self.checks),
            'reasons': list(self.reasons),
        }

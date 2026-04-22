from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ReadinessResult:
    connector_id: str
    status: str
    checks: Dict = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)
    evidence: Dict = field(default_factory=dict)
    profile: Optional[str] = None

    def to_dict(self):
        return {
            'connector_id': self.connector_id,
            'status': self.status,
            'checks': dict(self.checks),
            'reasons': list(self.reasons),
            'evidence': dict(self.evidence),
            'profile': self.profile,
        }

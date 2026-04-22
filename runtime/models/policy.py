from dataclasses import dataclass, field
from typing import Dict, Any, List


@dataclass
class PolicyDecision:
    allowed: bool
    reasons: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"allowed": self.allowed, "reasons": self.reasons, "metadata": self.metadata}

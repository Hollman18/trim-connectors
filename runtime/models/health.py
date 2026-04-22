from dataclasses import dataclass, field
from typing import Dict, Any

@dataclass
class HealthSnapshot:
    status: str
    summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"status": self.status, "summary": self.summary}

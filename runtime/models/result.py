from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class ExecutionResult:
    status: str
    records: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    errors: List[Dict[str, Any]] = field(default_factory=list)

    def add_runtime_metadata(self, **kwargs) -> None:
        self.metadata.setdefault('runtime', {})
        self.metadata['runtime'].update(kwargs)

    def set_outcome(self, outcome: str) -> None:
        self.add_runtime_metadata(outcome=outcome)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'status': self.status,
            'records': self.records,
            'metadata': self.metadata,
            'errors': self.errors,
        }

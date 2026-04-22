from dataclasses import dataclass, field
from datetime import datetime, UTC
from typing import Any, Dict, Optional


@dataclass
class AuditEvent:
    event_type: str
    payload: Dict[str, Any]
    event_id: Optional[str] = None
    correlation_id: Optional[str] = None
    severity: str = 'info'
    summary: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self):
        return {
            'event_type': self.event_type,
            'event_id': self.event_id,
            'correlation_id': self.correlation_id,
            'severity': self.severity,
            'summary': self.summary,
            'payload': self.payload,
            'timestamp': self.timestamp,
        }

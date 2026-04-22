from dataclasses import dataclass, field
from datetime import datetime, UTC
from typing import Dict, Any


@dataclass
class EdgeEvent:
    event_type: str
    payload: Dict[str, Any]
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self):
        return {
            'event_type': self.event_type,
            'payload': self.payload,
            'created_at': self.created_at,
        }

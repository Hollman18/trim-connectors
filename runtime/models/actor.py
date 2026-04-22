from dataclasses import dataclass, field
from typing import List


@dataclass
class Actor:
    actor_id: str
    roles: List[str] = field(default_factory=list)
    tenant_ids: List[str] = field(default_factory=list)

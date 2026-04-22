from dataclasses import dataclass, field
from typing import List


@dataclass
class PermissionRule:
    effect: str
    operations: List[str] = field(default_factory=list)
    connectors: List[str] = field(default_factory=list)
    tenants: List[str] = field(default_factory=list)

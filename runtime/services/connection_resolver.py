from __future__ import annotations

from pathlib import Path
import json


class ConnectionResolver:
    """Resolves a connection reference into connector-ready configuration.

    Current implementation supports:
    - direct dictionaries passed by caller
    - JSON file paths as connection refs
    """

    def resolve(self, connection_ref):
        if connection_ref is None:
            return {}
        if isinstance(connection_ref, dict):
            return connection_ref
        path = Path(str(connection_ref))
        if path.exists() and path.is_file():
            return json.loads(path.read_text())
        raise FileNotFoundError(f"connection ref not found: {connection_ref}")

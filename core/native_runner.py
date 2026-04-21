from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List


class NativeConnectorRunner:
    def __init__(self, command: List[str]):
        self.command = command

    def run(self, payload: Dict[str, Any], timeout_seconds: int = 10) -> Dict[str, Any]:
        proc = subprocess.run(
            self.command,
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
        )
        if not proc.stdout.strip():
            return {
                'connector': 'native',
                'status': 'error',
                'source': {'host': 'unknown', 'type': 'native', 'vendor': 'unknown'},
                'timestamp': '1970-01-01T00:00:00Z',
                'data': {'domain': 'raw', 'records': [], 'metadata': {}},
                'elapsed_seconds': 0.0,
                'error': {'code': 'native_no_output', 'message': proc.stderr.strip() or 'native connector returned no output', 'details': {}},
            }
        return json.loads(proc.stdout)

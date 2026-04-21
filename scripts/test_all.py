#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.registry import REGISTRY

results = {}
for connector_id in REGISTRY:
    proc = subprocess.run(["python3", "scripts/test_connector.py", "--connector", connector_id, "--dry-run"], capture_output=True, text=True)
    results[connector_id] = {"returncode": proc.returncode, "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()}
print(json.dumps(results, ensure_ascii=False, indent=2))

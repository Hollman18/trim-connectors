#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
python3 -m pip install -r "$ROOT/requirements/ot.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/erp.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/cmms.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/crm.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/databases.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/channels.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/iot.txt" --break-system-packages || true
python3 -m pip install -r "$ROOT/requirements/integrations.txt" --break-system-packages || true
echo "trim-connectors dependencies installed"

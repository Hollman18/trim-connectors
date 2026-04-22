#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.config import RuntimeSettings
from runtime.models.request import ExecutionRequest
from runtime.services.execution_dispatcher import ExecutionDispatcher


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a minimum runtime request locally")
    parser.add_argument("--connector", required=True)
    parser.add_argument("--operation", required=True)
    parser.add_argument("--query", help="JSON object string", default="{}")
    parser.add_argument("--connection", help="JSON file path or inline JSON object")
    parser.add_argument("--base-dir", default='runtime_data')
    parser.add_argument("--show-captured-logs", action="store_true")
    args = parser.parse_args()

    query = json.loads(args.query)
    connection_ref = None
    if args.connection:
        stripped = args.connection.strip()
        connection_ref = json.loads(stripped) if stripped.startswith('{') else args.connection

    settings = RuntimeSettings(base_dir=Path(args.base_dir))
    dispatcher = ExecutionDispatcher(settings=settings)
    request = ExecutionRequest(
        connector_id=args.connector,
        operation=args.operation,
        query=query,
        connection_ref=connection_ref,
    )

    captured = StringIO()
    with redirect_stdout(captured), redirect_stderr(captured):
        result = dispatcher.execute(request)

    payload = result.to_dict()
    logs = captured.getvalue().strip()
    if logs:
        payload.setdefault('metadata', {})
        payload['metadata'].setdefault('runtime', {})
        payload['metadata']['runtime']['captured_logs'] = logs.splitlines()
    print(json.dumps(payload, indent=2))
    if args.show_captured_logs and logs:
        print('
# Captured logs
' + logs, file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

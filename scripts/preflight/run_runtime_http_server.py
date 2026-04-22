#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.api.http_server import run_server
from runtime.config import RuntimeSettings


def main() -> int:
    parser = argparse.ArgumentParser(description='Run minimum runtime HTTP server locally')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--base-dir', default='runtime_data')
    args = parser.parse_args()
    settings = RuntimeSettings(base_dir=Path(args.base_dir), http_host=args.host, http_port=args.port)
    server = run_server(settings=settings)
    print(f'Runtime HTTP server listening on http://{settings.http_host}:{settings.http_port}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

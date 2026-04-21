#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--connector-id', required=True)
    p.add_argument('--category', required=True)
    p.add_argument('--runtime', default='python')
    p.add_argument('--entrypoint', required=True)
    p.add_argument('--status', default='skeleton')
    p.add_argument('--priority', type=int, default=3)
    p.add_argument('--auth-type', default='credentials')
    p.add_argument('--recommended-library', default='tbd')
    args = p.parse_args()

    manifest = {
        'connector_id': args.connector_id,
        'category': args.category,
        'runtime': args.runtime,
        'entrypoint': args.entrypoint,
        'status': args.status,
        'priority': args.priority,
        'auth_type': args.auth_type,
        'recommended_library': args.recommended_library,
        'license_status': 'review',
        'compatibility_status': 'unknown',
        'network_requirements': [],
        'sdk_requirements': [],
        'supports': ['connect', 'test', 'read', 'discover'],
        'domains': ['raw'],
        'notes': [],
    }

    out = Path('manifests') / f"{args.connector_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2))
    print(out)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

VALID_RUNTIMES = {'python', 'dotnet', 'java', 'go', 'cpp'}
VALID_AUTH_TYPES = {'ip_port', 'credentials', 'apikey', 'oauth2', 'cert', 'token', 'linked'}
VALID_STATUSES = {
    'research',
    'skeleton',
    'implemented',
    'implemented-v1',
    'implemented-v2',
    'implemented-v2-hardened',
    'implemented-locally',
    'implemented-locally-hardened',
    'lab-tested',
    'field-tested',
    'production-ready',
}
VALID_LICENSE_STATUSES = {'approved', 'review', 'blocked', 'approved-with-caveat'}
VALID_COMPATIBILITY_STATUSES = {
    'unknown',
    'probable',
    'guarded',
    'local-ready',
    'local_validated',
    'local_validated_remote_pending',
    'locally_validated',
    'locally_validated_with_mocked_driver_real_historian_pending',
    'locally_validated_with_mocked_driver_real_instance_pending',
    'locally-validated-only',
    'deployment-dependent',
    'gateway-only',
    'http-api',
    'partial-local',
    'medium',
    'medium-high',
    'high',
}


def _load_registry():
    root = Path('/root/trim-connectors')
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    module = importlib.import_module('core.registry')
    return getattr(module, 'REGISTRY', {})


def main() -> int:
    root = Path('/root/trim-connectors/manifests')
    docs_root = Path('/root/trim-connectors/docs/connectors')
    errors = []
    registry = _load_registry()

    for path in sorted(root.glob('*.json')):
        try:
            payload = json.loads(path.read_text())
        except Exception as e:
            errors.append(f'{path.name}: invalid json: {e}')
            continue

        required = ['connector_id', 'category', 'runtime', 'status', 'auth_type', 'recommended_library', 'entrypoint']
        for key in required:
            if key not in payload:
                errors.append(f'{path.name}: missing {key}')

        connector_id = payload.get('connector_id')
        entrypoint = payload.get('entrypoint')
        status = payload.get('status')
        license_status = payload.get('license_status')
        compatibility_status = payload.get('compatibility_status')

        if payload.get('runtime') not in VALID_RUNTIMES:
            errors.append(f"{path.name}: invalid runtime {payload.get('runtime')}")
        if payload.get('auth_type') not in VALID_AUTH_TYPES:
            errors.append(f"{path.name}: invalid auth_type {payload.get('auth_type')}")
        if status not in VALID_STATUSES:
            errors.append(f"{path.name}: invalid status {status}")
        if license_status and license_status not in VALID_LICENSE_STATUSES:
            errors.append(f"{path.name}: invalid license_status {license_status}")
        if compatibility_status and compatibility_status not in VALID_COMPATIBILITY_STATUSES:
            errors.append(f"{path.name}: invalid compatibility_status {compatibility_status}")
        if connector_id != path.stem:
            errors.append(f"{path.name}: connector_id does not match filename")

        if 'supports' in payload and not isinstance(payload['supports'], list):
            errors.append(f"{path.name}: supports must be a list")
        if 'domains' in payload and not isinstance(payload['domains'], list):
            errors.append(f"{path.name}: domains must be a list")
        if 'notes' in payload and not isinstance(payload['notes'], list):
            errors.append(f"{path.name}: notes must be a list")

        is_skeleton = status in {'research', 'skeleton'}
        if connector_id not in registry:
            if not is_skeleton:
                errors.append(f"{path.name}: non-skeleton connector_id not found in registry")
        elif entrypoint and registry.get(connector_id) != entrypoint:
            errors.append(f"{path.name}: entrypoint does not match registry")
        elif entrypoint:
            try:
                mod_name, cls_name = entrypoint.split(':', 1)
                mod = importlib.import_module(mod_name)
                getattr(mod, cls_name)
            except Exception as exc:
                errors.append(f"{path.name}: entrypoint import failed: {exc}")

        if not (docs_root / f'{path.stem}.md').exists():
            errors.append(f"{path.name}: missing docs/connectors/{path.stem}.md")

        if status in {'implemented-locally', 'implemented-locally-hardened', 'lab-tested', 'field-tested', 'production-ready'}:
            if not payload.get('notes'):
                errors.append(f"{path.name}: mature status requires notes")
            if not payload.get('supports'):
                errors.append(f"{path.name}: mature status requires supports")

        if license_status == 'approved-with-caveat' and not payload.get('notes'):
            errors.append(f"{path.name}: approved-with-caveat requires explanatory notes")

        if is_skeleton and connector_id not in registry and not entrypoint:
            errors.append(f"{path.name}: modeled skeleton connectors still require an entrypoint placeholder")

    if errors:
        print('\n'.join(errors))
        return 1
    print('MANIFESTS_OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

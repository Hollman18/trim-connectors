# Manifests

This directory stores structured metadata for connectors.

## Current role

Manifests are no longer placeholders; they are part of active catalog governance.

They are used to:
- validate connector metadata
- enforce runtime/auth/status/license vocabulary
- check doc coverage
- communicate maturity and scope honestly
- support audits and readiness reviews

## Minimum expected fields
- `connector_id`
- `category`
- `runtime`
- `entrypoint`
- `status`
- `auth_type`
- `recommended_library`

## Recommended supporting fields
- `license_status`
- `compatibility_status`
- `network_requirements`
- `sdk_requirements`
- `supports`
- `domains`
- `notes`

## Rule of honesty
A manifest must describe the real implemented scope, not an aspirational vendor-wide promise.

## Important catalog distinction
This directory may contain both:
- **active implemented connectors** already present in the registry
- **modeled backlog connectors** still in `research` or `skeleton`

A connector in `research` or `skeleton` may exist in the catalog without being active in the runtime registry yet.

## Validation
Use:
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/validate_manifests.py
```

# Operation Summary Model

## Purpose

Define the minimum normalized summary that future platform/runtime execution should produce for a connection operation.

## Core fields
- `tenant_id`
- `connection_id`
- `connector_id`
- `operation_kind` (`test`, `discover`, `read`, `sync`, `preflight`, etc.)
- `runtime_mode` (`local`, `edge`, future variants)
- `host_profile` if known
- `status` (`success`, `partial`, `failed`, `blocked`, `dry_run`)
- `started_at`
- `finished_at`
- `duration_ms`
- `error_code` if relevant
- `result_summary`

## Design rule

This summary sits above connector-local logs.
It should tell an operator or future integrator what happened without forcing them to inspect raw connector internals first.

## Status semantics

- `success` = operation completed as intended
- `partial` = operation completed with meaningful gaps/caveats
- `failed` = operation attempted but did not complete successfully
- `blocked` = operation was prevented before meaningful execution
- `dry_run` = operation produced execution planning output without live execution

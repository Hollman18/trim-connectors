# Audit Event Model

## Purpose

Define the minimum audit structure for future platform/runtime operations.

## Minimum audit fields
- `tenant_id`
- `connection_id`
- `connector_id`
- `actor_type` (`user`, `service`, `agent`, `system`)
- `actor_id` if known
- `operation_kind`
- `requested_capability`
- `approval_context` if relevant
- `policy_context` if relevant
- `result` (`allowed`, `denied`, `failed`, `completed`, `partial`)
- `started_at`
- `finished_at`
- `error_code` if relevant
- `audit_summary`

## Important rule

Audit events should capture the platform interpretation of the action, not merely duplicate connector-local output.

## Relationship to operation status

When an audit event is associated with a concrete operation, its `result` should remain compatible with the operation summary status, while still reflecting the audit lens:
- `allowed` / `denied` emphasize policy/approval outcome
- `completed` / `partial` / `failed` emphasize execution outcome

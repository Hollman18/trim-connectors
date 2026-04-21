# Health and Status Model

## Purpose

Define the minimum platform-level health semantics for future runtime operation.

## Distinction

### Connector-local logging
Describes low-level events, retries, warnings, or protocol-specific failures.

### Platform-level health
Describes whether a connection/runtime relationship appears healthy enough for operational use.

## Minimum health fields
- `tenant_id`
- `connection_id`
- `connector_id`
- `current_health_state` (`healthy`, `degraded`, `failing`, `unknown`)
- `last_success_at`
- `last_failure_at`
- `last_error_code` if relevant
- `recent_runtime_mode`
- `recent_host_profile` if known
- `health_summary`

## Important rule

Health state should not be derived from a single log line alone.
It should reflect connection-level operational interpretation.

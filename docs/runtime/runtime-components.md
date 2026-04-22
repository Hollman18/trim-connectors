# Runtime Components

## Purpose

Describe the minimum internal component model for the platform runtime.

## Components

### CatalogResolver
Inputs:
- `connector_id`

Outputs:
- manifest-derived connector definition
- registry entrypoint
- capability summary

### ConnectionResolver
Inputs:
- `tenant_id`
- `connection_id`

Outputs:
- connection instance
- associated profile
- associated policy
- associated secret ref

### PolicyGate
Inputs:
- actor
- operation mode
- requested capability/operation
- connection policy

Outputs:
- allowed / denied / approval required / temporarily blocked

### ConnectorRunnerAdapter
Inputs:
- resolved connector entrypoint
- resolved runtime config
- operation payload

Outputs:
- connector result
- structured connector/platform error

### ResultMapper
Inputs:
- raw connector result
- operation context

Outputs:
- northbound response envelope

### AuditEmitter
Inputs:
- operation context
- result / error

Outputs:
- audit event payload

### HealthUpdater
Inputs:
- operation result/error
- connection instance

Outputs:
- updated health state

### RuntimeStateHook
Inputs:
- discovery result
- sync job state
- health/audit side effects

Outputs:
- persisted or emitted runtime state boundary artifacts

## Important note

These are architectural runtime components.
They do not imply separate processes yet.
They may initially be implemented inside one service/worker boundary.

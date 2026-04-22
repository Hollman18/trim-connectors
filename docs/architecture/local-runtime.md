# Local Runtime

## Purpose

Define the recommended **local / integrated mode** for `trim-connectors`.

This is the primary runtime target immediately after the minimum platform runtime model.

## Definition

Local mode means:
- the connector runtime executes near the main Trim backend environment
- connector execution remains logically decoupled from Trim business logic
- user experience may still appear fully native in Trim

## Key principle

Local mode is **not** the same as embedding raw connector protocol logic directly inside the core Trim business backend.

It means close deployment and lower operational distance, while still preserving runtime boundaries.

## Recommended deployment shape

### Preferred
- Trim frontend
- Trim backend
- trim-connectors runtime service/worker boundary
- shared or nearby infrastructure

The local runtime may initially combine API-serving and worker execution in one local boundary, as long as the boundary remains conceptually separate from the core Trim business backend.

### Acceptable early form
- same host / same cluster / same deployment environment
- separate service or worker process boundary

## Responsibilities in local mode

### Trim
- UI and product workflows
- connection management UX
- business logic
- processed/raw product storage

### trim-connectors local runtime
- execute connection operations
- apply policy gate
- perform connector invocation
- emit health/audit side effects
- return northbound responses

## Benefits of local mode
- simpler deployment for early product stages
- low latency for UI-driven validation flows
- easier initial operations and support
- good fit for database/API/integration connectors

## Constraints / risks
- some OT connectors may still be poor fits for purely central/local execution if plant network reachability is limited
- local mode should not be mistaken for permanent universal deployment strategy
- runtime isolation still matters even when colocated
- the same northbound contract should remain valid later if execution for a subset of connectors moves to edge/remote mode

## Recommended local-mode operations

Excellent fit:
- `test`
- `discover`
- bounded `read`
- moderate ingestion syncs for reachable systems

Use with caution:
- heavy OT polling across fragile plant networks
- large historian pulls without buffering strategy
- sensitive action/control operations without mature approval/audit flow

## Important design rule

Everything designed for local mode should preserve a future path to edge/remote mode.
Local mode must be a deployment mode, not a separate platform model.

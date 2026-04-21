# Platform API

## Purpose

Define the northbound API contract that `trim-connectors` should expose to:
- Trim
- Factory Ops Brain / OpenClaw
- future internal workers/control-plane components

This document is API-contract-first, not implementation-first.

## Design principles

1. **Connection-centric**
   - consumers operate on `ConnectionInstance` objects, not raw connector classes

2. **Tenant-scoped**
   - every operation must be associated with a tenant context

3. **Mode-explicit**
   - every operational request must declare its mode (`ingestion`, `interactive-query`, `controlled-action`)

4. **Structured errors**
   - no raw connector exceptions should leak northbound as the only signal

5. **Policy-aware**
   - the API should be able to deny, restrict, or require approval for operations

## API capability groups

### A. Catalog API
- list available connector definitions
- retrieve one connector definition
- retrieve connector manifest/capability summary

### B. Connection API
- create/update/delete/list/get connection instances
- attach policies, profiles, and secrets references

### C. Validation API
- test a connection
- discover a connection
- preview health/log/audit summaries

### D. Read / Execution API
- execute read-oriented requests
- trigger ingestion-oriented sync jobs
- execute controlled actions when future policy allows

### Important distinction
Read/discover/test are primarily operational request APIs.
`sync` is primarily a job-triggering API and should be modeled as asynchronous-by-default.

### E. Operational history API
- retrieve discovery snapshots
- retrieve audit events
- retrieve sync job history

## Suggested endpoint families

### Catalog
- `GET /connectors`
- `GET /connectors/{connector_id}`

### Connections
- `GET /tenants/{tenant_id}/connections`
- `POST /tenants/{tenant_id}/connections`
- `GET /tenants/{tenant_id}/connections/{connection_id}`
- `PATCH /tenants/{tenant_id}/connections/{connection_id}`
- `DELETE /tenants/{tenant_id}/connections/{connection_id}`

### Validation
- `POST /tenants/{tenant_id}/connections/{connection_id}/test`
- `POST /tenants/{tenant_id}/connections/{connection_id}/discover`
- `GET /tenants/{tenant_id}/connections/{connection_id}/health`

### Execution
- `POST /tenants/{tenant_id}/connections/{connection_id}/read`
- `POST /tenants/{tenant_id}/connections/{connection_id}/sync`
- `POST /tenants/{tenant_id}/connections/{connection_id}/action`  # future/guarded

### Optional future approval endpoints
- `POST /tenants/{tenant_id}/connections/{connection_id}/action-approvals`
- `GET /tenants/{tenant_id}/connections/{connection_id}/action-approvals/{approval_id}`

### History
- `GET /tenants/{tenant_id}/connections/{connection_id}/discoveries`
- `GET /tenants/{tenant_id}/connections/{connection_id}/audit`
- `GET /tenants/{tenant_id}/connections/{connection_id}/sync-jobs`

## Common request envelope

Suggested minimum shape for operational calls:

```json
{
  "mode": "interactive-query",
  "requestId": "optional-client-request-id",
  "actor": {
    "type": "trim-user",
    "id": "user-123"
  },
  "operation": {
    "name": "read",
    "payload": {}
  }
}
```

## Common response envelope

```json
{
  "ok": true,
  "tenantId": "tenant-a",
  "connectionId": "conn-1",
  "connectorId": "mssql",
  "mode": "interactive-query",
  "result": {},
  "meta": {
    "requestId": "abc",
    "runtimeMode": "local",
    "durationMs": 142
  }
}
```

## Common error envelope

```json
{
  "ok": false,
  "tenantId": "tenant-a",
  "connectionId": "conn-1",
  "connectorId": "mssql",
  "mode": "interactive-query",
  "error": {
    "code": "auth_error",
    "message": "Authentication failed",
    "retryable": false,
    "approvalRequired": false,
    "details": {}
  },
  "meta": {
    "requestId": "abc",
    "runtimeMode": "local",
    "durationMs": 142
  }
}
```

## Test contract

### Request
- tenant context
- connection id
- mode usually `interactive-query`
- optional test payload overrides

### Response
Should include at least:
- connection status result
- connector result summary
- timing
- runtime mode
- structured success/failure

## Discover contract

### Response goals
- preview structure/metadata from the source
- usable by Trim UI
- usable by mapping workflows
- optionally persisted as `DiscoverySnapshot`

## Read contract

### Response goals
- bounded read/query result
- connector result normalized enough for northbound handling
- not necessarily canonical business data

## Sync contract

### Response goals
Should create/return a `SyncJob` representation.
Prefer returning a queued/running job resource rather than a large synchronous data payload.

## Policy interaction

Northbound API must be able to produce outcomes such as:
- allowed
- denied
- approval required
- unsupported by connector
- unsupported by policy

An approval-required response should remain distinct from both hard denial and runtime failure.

## Non-goals for this phase

This document does not lock:
- transport protocol for the API (HTTP is likely, but not the only possible transport)
- final auth model of the northbound service
- final persistence storage design

Those belong to later phases.

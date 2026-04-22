# Platform API Examples

## Example 1 — Test a connection

```json
{
  "mode": "interactive-query",
  "actor": {
    "type": "trim-user",
    "id": "user-42"
  },
  "operation": {
    "name": "test",
    "payload": {}
  }
}
```

## Example 2 — Interactive read

```json
{
  "mode": "interactive-query",
  "actor": {
    "type": "agent",
    "id": "factory-ops-brain"
  },
  "operation": {
    "name": "read",
    "payload": {
      "query": "..."
    }
  }
}
```

## Example 3 — Ingestion sync trigger

```json
{
  "mode": "ingestion",
  "actor": {
    "type": "trim-backend",
    "id": "sync-worker"
  },
  "operation": {
    "name": "sync",
    "payload": {
      "jobType": "poll"
    }
  }
}
```

## Example 4 — Policy denial response

```json
{
  "ok": false,
  "tenantId": "tenant-a",
  "connectionId": "conn-1",
  "connectorId": "sap_s4hana",
  "mode": "controlled-action",
  "error": {
    "code": "policy_denied",
    "message": "Operation is not allowed by policy",
    "retryable": false,
    "approvalRequired": false,
    "details": {}
  },
  "meta": {
    "runtimeMode": "local"
  }
}
```

## Example 5 — Approval required response

```json
{
  "ok": false,
  "tenantId": "tenant-a",
  "connectionId": "conn-1",
  "connectorId": "erp_x",
  "mode": "controlled-action",
  "error": {
    "code": "approval_required",
    "message": "Operation requires approval before execution",
    "retryable": false,
    "approvalRequired": true,
    "details": {
      "approvalScope": "human-in-the-loop"
    }
  },
  "meta": {
    "runtimeMode": "local"
  }
}
```

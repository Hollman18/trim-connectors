# Stage 3 Priority Observability Objects

## Purpose

Define the main platform-level observability objects that Stage 3 should operationalize.

## Object O1 — Connection operation summary
Captures:
- tenant_id
- connection_id
- connector_id
- operation kind
- runtime mode / host profile if known
- status/result summary
- timing bounds

## Object O2 — Connection health snapshot
Captures:
- current health state
- last success
- last failure
- recent error indicator
- runtime context if relevant

## Object O3 — Audit event
Captures:
- actor type/id
- requested operation
- approval/policy context when relevant
- outcome
- time bounds

## Object O4 — Sync/discovery/read evidence
Captures:
- evidence that an operation occurred
- evidence of scope/result/caveat
- future debugging/review value

## Rule

These objects are platform-level and should sit above raw connector-local logs.

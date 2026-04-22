# Platform Observability Plan

## Purpose

Define the next observability layer needed once `trim-connectors` evolves from connector catalog/runtime code into an operational platform service.

## Problem statement

Current logging and errors are strong at connector level, but platform-scale operation will require higher-level observability that is tenant-aware, connection-aware, and mode-aware.

## Goals

- make platform execution traceable across tenants/connections/operations
- define a minimum audit and health model for the runtime platform
- improve future operability for Trim/OpenClaw integration without coupling runtime internals into product UX

## Minimum observability objects

### 1. Connection operation summary
Should identify:
- tenant_id
- connection_id
- connector_id
- operation_name
- runtime_mode
- start/end timestamps
- result status
- error code summary if any

### 2. Connection health signal
Should distinguish:
- current health state
- last success
- last failure
- latency hints
- runtime mode involved

### 3. Audit event
Should support:
- actor type/id
- requested capability/operation
- approval state if relevant
- result
- traceable time bounds

### 4. Sync/discovery evidence
Should support later review and debugging.

## Implementation direction

Observability should be implemented above connector-local logs, not by replacing them.
The platform should wrap connector outputs into normalized operational evidence.

## Near-term outputs
- platform log envelope proposal
- health/audit/sync summary model
- runtime instrumentation checklist

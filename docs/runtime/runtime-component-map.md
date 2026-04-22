# Runtime Component Map

## Purpose

Define the minimum serious component set for the future `trim-connectors` runtime.

## Components

### C1 — Connection Resolver
Resolves:
- tenant-scoped connection identity
- connector selection
- effective config payload
- secret references / resolved secret handles
- runtime mode / host context if relevant

### C2 — Policy Gate
Evaluates:
- allowed / blocked / approval-required
- operation-kind safety
- tenant/connection restrictions

### C3 — Execution Dispatcher
Routes an execution request to the correct connector runtime path with bounded operation context.

### C4 — Connector Runner Adapter
Bridges runtime execution into the connector implementation without leaking raw connector internals into the platform boundary.

### C5 — Result Mapper
Transforms connector-local results and failures into normalized platform outputs.

### C6 — Observability Emitter
Produces operation summaries, health signals, audit events and envelopes.

### C7 — Sync Boundary
Represents the minimum async/sync job boundary for operations that should not be treated as inline reads.

## Rule

This is the minimum runtime set for a serious platform baseline, not the final long-term component inventory.

# Runtime Minimum Platform

## Purpose

Define the first operational runtime shape that turns `trim-connectors` into a minimal executable platform rather than only a catalog + technical connector codebase.

## Goal of this phase

The goal is **not** to build the final distributed runtime.
The goal is to define the minimum runtime architecture that can:
- execute against `ConnectionInstance`
- respect `tenant_id`
- consume `ConnectionPolicy`
- expose northbound operations in a consistent way
- reuse the existing connector runtime already present in the repo

## Core runtime components

### 1. Catalog Resolver
Resolves `ConnectorDefinition` data from manifests/registry/docs.

### 2. Connection Resolver
Resolves `ConnectionInstance` context.
This includes:
- connector id
- config payload
- profile
- secret reference
- policy
- runtime mode

### 3. Operation Dispatcher
Receives a northbound request and routes it to the correct runtime path.
Examples:
- `test`
- `discover`
- `read`
- `sync`
- future `action`

### 4. Policy Gate
Checks whether the requested operation is allowed before execution.

### 5. Connector Runner Adapter
Bridges the platform request into the existing connector implementation model already used in the repo.

### 6. Result Mapper
Normalizes connector results into northbound response envelopes.

### 7. Audit / Health Hooks
Records operational evidence for:
- audit events
- connection health updates
- sync job state
- discovery snapshot creation

### 8. Runtime State Hook
Provides the minimum place where operation side effects can be persisted or surfaced, even if final storage architecture is deferred.

## Important principle

The minimum runtime should **wrap** the existing connector runtime, not replace it.

## Minimal execution flow

1. receive request
2. resolve tenant context
3. resolve connection instance
4. resolve secret references/profile defaults
5. check policy and risk
6. dispatch to connector runner adapter
7. normalize result/error
8. emit audit/health side effects
9. return response

## Minimum supported operations in phase 5

### Required
- `test`
- `discover`
- `read`

### Strongly recommended
- `sync` as job-triggering abstraction

### Not required yet
- full approval workflow implementation
- full edge runtime
- advanced orchestration
- final persistence layer

## Runtime mode support in this phase

### Local mode
Primary target of Phase 5.
The runtime may run near the Trim backend or as a colocated service/worker boundary.

### Edge mode
Not implemented in this phase, but the runtime model must not block it.

## Output of this phase

After this phase, the platform should conceptually know how to execute:
- a tenant-scoped connection
- through a policy gate
- against the existing connector code
- with normalized results

That is the minimum viable platform runtime boundary.

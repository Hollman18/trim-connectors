# Connection Lifecycle

This document defines the recommended lifecycle of a `ConnectionInstance`.

## States

### 1. `draft`
Connection exists but is incomplete.
- config may be partial
- not valid for execution yet

### 2. `configured`
Connection config is structurally complete.
- required fields present
- secrets reference resolved at configuration level
- not yet proven against the real target

### 3. `validated`
Connection has passed a recent `test` operation.
- target reachable
- auth works at least minimally
- basic execution contract confirmed

### 4. `active`
Connection is validated and approved for ongoing use.
- may be used by ingestion and/or interactive flows according to policy

### 5. `degraded`
Connection still exists but health is impaired.
- repeated failures
- unstable target
- permissions changed
- timeout/latency issues

### 6. `disabled`
Connection intentionally blocked from execution.
- administrative action
- policy issue
- security event
- maintenance window

### 7. `archived`
Connection is retained for history/audit but is not operational.

## Transition examples

- `draft` -> `configured`
- `configured` -> `validated`
- `validated` -> `active`
- `active` -> `degraded`
- `degraded` -> `active`
- `active` -> `disabled`
- `disabled` -> `active`
- `disabled` -> `archived`

## Important rule

A connector definition never becomes validated or degraded.
Those are properties of a **ConnectionInstance**, not of the catalog connector.

## Relationship with health

Lifecycle state and health are related but not identical.

Examples:
- a connection may be `active` but `degraded`
- a connection may be `validated` yet not fully `active` for scheduled ingestion
- a connection may be `disabled` regardless of recent technical health

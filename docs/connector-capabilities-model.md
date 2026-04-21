# Connector Capabilities Model

This document defines the capability vocabulary that the platform should use above individual connector implementations.

## Capability families

### Core lifecycle
- `connect`
- `test`
- `discover`
- `read`

### Extended read/query
- `historical_read`
- `metadata_read`
- `browse`
- `query`
- `stream`

### Operational actions
- `write`
- `action`
- `ack`
- `control`
- `admin`

## Risk classification

Every exposed operation should eventually be classifiable by risk.

### `safe-read`
- read-only
- bounded
- no state change

### `safe-query`
- read-oriented but potentially broader than a simple read
- still no intended external state change

### `guarded-write`
- modifies state in a bounded/expected way
- requires policy control

### `dangerous-control`
- may affect equipment/process/business-critical state
- requires strict policy and typically human approval

### `admin-only`
- administrative or privileged actions
- restricted to tightly controlled contexts

## Important rule

Not every connector should expose every capability family.

The platform must prefer **honest declared capabilities** over generic claims.

## Relation to manifests

Connector manifests can continue to express low-level `supports`, but platform-level capability classes should eventually map them to a normalized vocabulary for:
- Trim UI
- policy engine
- agent access control
- audit and risk display

Capabilities belong to the **connector definition**.
Risk and approval requirements apply at the **operation instance / policy** level.

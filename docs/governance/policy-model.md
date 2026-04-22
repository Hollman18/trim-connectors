# Policy Model

## Purpose

Define how `trim-connectors` governs what operations are allowed, restricted, denied, or approval-gated.

## Core principle

Connector capability is **not** the same as permission.
A connector may support an operation technically, but policy determines whether a given tenant/actor/connection may execute it.

## Scope of policy

Policy should be applicable at least to:
- a tenant
- a connection instance
- an actor type
- an operation mode
- a capability/risk level

## Policy objects

### ConnectionPolicy
Primary policy object attached to a `ConnectionInstance`.

### AgentConnectorPermission
Agent-specific derived restriction/allow object.
It should never broaden permissions beyond the parent `ConnectionPolicy`; it may only narrow or specialize them for the agent context.

## Policy dimensions

### 1. Allowed modes
Examples:
- `ingestion`
- `interactive-query`
- `controlled-action`

### 2. Allowed capabilities
Examples:
- `connect`
- `test`
- `discover`
- `read`
- `historical_read`
- `query`
- `write`
- `action`
- `admin`

### 3. Risk ceiling
Examples:
- `safe-read`
- `safe-query`
- `guarded-write`
- `dangerous-control`
- `admin-only`

A policy should never permit an operation whose risk exceeds the policy ceiling.

### 4. Approval mode
Suggested values:
- `none`
- `human-in-the-loop`
- `role-gated`
- `scheduled-only`
- `always-deny`

### 5. Actor restrictions
Examples:
- human users only
- backend workers only
- agents allowed only for read/query
- agents denied for action/admin

### 6. Temporal restrictions
Examples:
- business-hours only
- maintenance window only
- scheduled sync window only

### 7. Rate / concurrency restrictions
Examples:
- maximum requests per minute
- maximum concurrent syncs
- maximum discovery payload size / frequency

## Default policy rule

If a connection has no explicit policy, the platform should behave according to the safest default possible.

Recommended default:
- allow only bounded read-oriented operations needed for explicit validation flows
- deny controlled actions
- require explicit policy for agent live access
- prefer human/backend-triggered validation actions over autonomous agent access by default

## Deny-by-default principle

For anything that can modify external state, the platform should prefer deny-by-default unless explicitly permitted.

## Policy evaluation order

Suggested order:
1. tenant scope valid?
2. connection exists and is allowed in current status?
3. actor allowed?
4. mode allowed?
5. capability allowed?
6. risk within ceiling?
7. approval required?
8. time/rate/concurrency limits satisfied?
9. execute

## Possible policy outcomes
- `allowed`
- `denied`
- `approval_required`
- `temporarily_blocked`
- `rate_limited`
- `unsupported_by_policy`

## Important distinction

A policy denial is not the same as:
- connector unsupported capability
- runtime failure
- auth failure

Those must remain distinguishable in audit and northbound responses.

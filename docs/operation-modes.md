# Operation Modes

`trim-connectors` must support multiple operation modes because not every connector use-case is the same.

## 1. ingestion

### Purpose
Use connectors to pull or fetch data into Trim-owned storage for later processing.

### Typical usage
- periodic syncs
- historical backfills
- metadata snapshots
- scheduled polling
- raw ingestion into product data stores

### Typical caller
- Trim backend / sync workers

### Characteristics
- often asynchronous
- can be batched
- usually read-only
- should be observable and auditable
- may tolerate higher latency than interactive flows

## 2. interactive-query

### Purpose
Use connectors to answer a live question or inspect a live system in real time.

### Typical usage
- test connection from UI
- discover metadata from UI
- agent asks for current state of an external system
- operator requests a live lookup

### Typical caller
- Trim UI/backend
- Factory Ops Brain / OpenClaw

### Characteristics
- interactive latency matters more
- should be bounded and safe by default
- usually read-only or safe-query only
- should return clear structured errors

## 3. controlled-action

### Purpose
Execute non-read operations when explicitly allowed by connector scope and policy.

### Typical usage
- controlled write/update in a business system
- acknowledged action against a supported external system
- safe operational command where product/policy allows it

### Typical caller
- Trim backend
- Factory Ops Brain / OpenClaw under policy and approval rules

### Characteristics
- highest risk mode
- must be policy-gated
- may require explicit approval
- must be auditable
- must not be assumed available for every connector

## Mode selection rule

Every northbound operation should declare its mode explicitly.
Mode belongs to the **request/operation instance**, not to the connector definition in abstract.

### Why
Because mode affects:
- allowed operations
- timeouts
- policy
- audit requirements
- error handling expectations
- UI/UX behavior

## Non-goal

Modes are not the same as connector operations.
For example, `read` may appear in both `ingestion` and `interactive-query`, but with different expectations and controls.

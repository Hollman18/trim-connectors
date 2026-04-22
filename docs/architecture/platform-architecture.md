# Platform Architecture

## Purpose

`trim-connectors` evolves from a connector catalog plus runtime code into a **Connector Fabric / Access Platform**.

Its job is to provide controlled access to external systems for two main consumers:
1. **Trim** as the main product application, primarily for data ingestion and connection management UX
2. **Factory Ops Brain / OpenClaw** as the tenant-specific agent runtime, for live queries and controlled operations when policy allows

## What trim-connectors is

`trim-connectors` is:
- a governed connector catalog
- a shared connector runtime
- a platform for connection execution
- a technical access layer to external software/equipment
- a future local/edge execution substrate

## What trim-connectors is not

It is not:
- the main analytics/business application
- the visualization platform
- the canonical business data model for OEE/traceability/energy
- the AI agent framework itself
- a place to embed all tenant-specific business semantics

## Architectural position

### External systems
- PLCs
- SCADA / historians
- MES
- ERP
- APIs / SaaS
- databases
- middleware / brokers
- edge / printers / metering / lab systems

### Connector Fabric
`trim-connectors`
- manages connector definitions
- executes connect/test/discover/read
- may support controlled action operations when explicitly allowed
- abstracts heterogeneous protocols and vendor surfaces

### Product application
Trim
- owns product UX
- owns business logic
- owns KPI processing / visualization
- owns tenant-facing connector configuration UX
- stores ingested raw/processed data in product data stores

### Agent platform
Factory Ops Brain + OpenClaw
- uses ingested data and processed data
- may request controlled live access through trim-connectors
- should never bypass connector policy/governance

## Architectural principle

The user experience can be **embedded in Trim**, but the **execution runtime should remain decoupled**.

That means:
- connector UX may appear native inside Trim
- connector execution should be handled by a runtime/service/worker layer rather than by embedding all protocol logic directly into the core Trim backend

## Target execution model

### Local / integrated mode
- trim-connectors runtime runs near the Trim backend
- suitable for simple deployments, pilots, and API/database-oriented connectors

### Edge / remote mode
- trim-connectors runtime runs in a plant/local environment
- suitable for OT/industrial connectivity where local network presence matters
- communicates northbound with Trim/control plane

The platform must be designed so that the same connector catalog and operation contracts can support both modes.

## Core architectural layers inside trim-connectors

1. **Catalog Layer**
   - manifests
   - connector docs
   - taxonomy
   - maturity / scope / compatibility metadata

2. **Runtime Layer**
   - connector loading
   - operation execution
   - retry / logging / structured errors

3. **Connection Instance Layer**
   - configured connection instances by tenant/environment
   - profiles, secrets references, health, state

4. **Policy / Governance Layer**
   - permissions
   - operation risk classes
   - approval requirements
   - tenant isolation

5. **Northbound API Layer**
   - stable interface for Trim and agent runtime consumers
   - must expose connection-centric operations rather than raw connector-class invocation

6. **Observability / Audit Layer**
   - health
   - logs
   - audit trail
   - execution traceability

7. **Deployment Mode Layer**
   - local/integrated
   - edge/remote

## Design constraints

- preserve the current connector catalog investment
- do not re-embed connector protocol complexity into Trim core
- support future edge runtime without redesigning connector contracts
- keep business semantics out of connector runtime where possible
- maintain honest scope and maturity claims

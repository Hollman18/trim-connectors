# System Boundaries

## Goal

Define clear ownership between the three main systems:
- **Trim**
- **trim-connectors**
- **Factory Ops Brain / OpenClaw**

## 1. Trim

### Owns
- product UX
- tenant-facing configuration UX
- user accounts and product-side permissions
- business logic
- KPI processing
- OEE / traceability / energy / quality / maintenance visualization
- raw and processed product-side storage
- connection management UI workflows
- mapping workflows from external data to business concepts

### Does not own
- protocol-specific connector implementation
- direct PLC/OT protocol stacks
- detailed vendor/runtime connector execution semantics
- direct uncontrolled live access from AI to external systems

## 2. trim-connectors

### Owns
- connector definitions and catalog metadata
- connector runtime execution
- technical access to external systems
- operation contracts like connect/test/discover/read
- future controlled action operations when explicitly allowed
- connection runtime behavior
- connection instances and their runtime lifecycle
- connector execution logging and health

### Does not own
- product business semantics
- KPI calculations
- dashboarding
- tenant-facing business UI
- free-form agent reasoning

## 3. Factory Ops Brain / OpenClaw

### Owns
- AI/agent reasoning
- explanations, predictions, summaries, investigations
- conversational workflows
- controlled use of tools and connectors under policy
- tenant-specific agent behavior

### Does not own
- connector protocol implementation
- raw connector runtime internals
- product KPI persistence
- main product business logic

## Data flow boundaries

### Ingestion path
External system -> trim-connectors -> Trim ingestion/storage -> business processing/visualization

### Live query path
Factory Ops Brain / OpenClaw -> trim-connectors northbound API -> external system

### Processed data path
Factory Ops Brain / OpenClaw -> Trim data/services -> processed data / KPIs / context

## Key boundary rule

If something is **protocol/vendor/runtime-specific**, it belongs in `trim-connectors`.

If something is **business/product-specific**, it belongs in Trim.

If something is **reasoning/conversational/agentic**, it belongs in Factory Ops Brain / OpenClaw.

## Security boundary rule

Agents must not directly bypass platform policy to reach arbitrary systems.
All live external-system access should flow through the governed connector platform interfaces.

# Trim Integration Overview

This document explains how `trim-connectors` should integrate with Trim as a product feature.

## UX principle

From the user's perspective, connectors should appear as a **native module inside Trim**.

Examples:
- create connection
- test connection
- discover source metadata
- configure sync
- review health
- allow agent access

## Execution principle

Even if the UX is native to Trim, connector execution should remain **decoupled from the core Trim business backend**.

That means:
- Trim owns the UI and product workflows
- `trim-connectors` owns technical execution

## What Trim needs from trim-connectors

### Catalog-facing
- list available connectors
- retrieve manifest/capabilities/requirements

### Connection-facing
- create and validate connection instances
- test a configured connection
- discover structure/metadata from a source
- trigger reads/syncs
- retrieve connection health/logs/audit summaries
- always act on a connection instance owned by a tenant context rather than invoking raw connector classes directly

### Future agent-facing integration
- allow governed live access to selected connections
- expose policy-safe operations for agents

## What trim-connectors should not push into Trim

- protocol-specific logic
- low-level vendor runtime semantics
- connector library dependency complexity
- direct uncontrolled OT/IT external-system operations

## Target product experience

Trim should feel like it has an embedded connector module.

But under the hood, connector execution should be performed by a runtime/service/worker boundary that can later support:
- local/integrated execution
- edge/remote execution
- better scaling and isolation

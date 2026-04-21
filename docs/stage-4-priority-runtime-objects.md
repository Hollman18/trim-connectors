# Stage 4 Priority Runtime Objects

## Purpose

Define the main runtime objects and boundaries that Stage 4 should operationalize.

## Object R1 — Connection Resolution Context
Captures:
- tenant scope
- connection identity
- connector selection
- config source(s)
- secret references
- runtime mode / host context if relevant

## Object R2 — Execution Request
Captures:
- operation kind
- requested capability
- bounded input payload
- policy context
- approval context if relevant

## Object R3 — Execution Result
Captures:
- normalized status
- connector result mapping
- caveats
- error code
- observability envelope linkage

## Object R4 — Runtime Policy Decision
Captures:
- allowed / blocked / approval-required
- reason summary
- relation to connection and operation kind

## Rule

These runtime objects should bridge platform design and future executable implementation without leaking raw connector behavior directly into higher-level platform semantics.

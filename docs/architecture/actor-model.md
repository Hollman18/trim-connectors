# Actor Model

## Purpose

Define the actor categories that may invoke the northbound connector platform.

## Actor types

### 1. `trim-user`
Human user interacting through Trim UX.

### 2. `trim-backend`
Trusted backend/service component of Trim.

### 3. `worker`
Scheduled or asynchronous execution worker.

### 4. `agent`
Factory Ops Brain / OpenClaw runtime acting under tenant policy.

### 5. `system`
Platform-internal/system actor.

## Why it matters

Policy, audit, and approval expectations differ by actor type.

## Recommended defaults

- `trim-user` → can typically test/discover/read under product permissions
- `trim-backend` → may run ingestion/sync workflows
- `worker` → may execute scheduled ingestion jobs
- `agent` → should default to bounded safe operations unless explicitly expanded
- `system` → reserved for controlled platform internals

## Important restriction

`agent` permissions should be opt-in and derived from connection policy, not assumed from generic tenant ownership alone.

## Important rule

Actor identity should be part of every meaningful operational request and every audit event.

# Local Deployment Boundary

## Purpose

Clarify what is colocated with Trim and what remains a runtime boundary in local mode.

## Boundary recommendation

### Product-facing boundary
Users interact with Trim as if connectors are native product functionality.

### Runtime boundary
Connector execution should still happen through a runtime/service/worker boundary, even if that boundary runs on the same host or cluster.

## Why keep the boundary
- isolate protocol/runtime complexity
- reduce coupling to Trim business backend
- preserve future path to edge runtime
- improve observability and operational control
- reduce blast radius of connector-specific failures

## Minimal local deployment topology

- `trim-frontend`
- `trim-backend`
- `trim-connectors-runtime`
- product database(s)
- optional message/job backend

## Early acceptable topology

In early deployments, `trim-connectors-runtime` may run:
- on the same VM/host as Trim backend
- in the same container cluster
- with a separate process or service boundary
- with API-serving and worker behavior combined in one runtime boundary if needed early on

## Not recommended

- importing all connector protocol logic directly into the core business backend process and treating that as the long-term architecture

## Reason

That approach makes later scale-out, OT isolation, and edge migration harder.

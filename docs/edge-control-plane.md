# Edge Control Plane

## Purpose

Describe the minimum control-plane expectations for an edge/remote connector runtime.

## Control plane responsibilities

A control plane should eventually be able to:
- register edge runtimes
- know which tenant/runtime/environment an edge instance belongs to
- deliver connector connection config and policy to the edge runtime
- receive health/heartbeat status
- receive audit/sync/discovery summaries
- coordinate versioning and future rollout behavior

## Minimum concepts

### EdgeRuntimeInstance
Represents a deployed edge runtime.
One edge runtime may serve multiple connection instances within the tenant/environment scope assigned to it.

### EdgeRuntimeRegistration
Represents its association with tenant/environment/control-plane knowledge.

### EdgeHeartbeat
Represents liveness/health reachability of the edge runtime.

## Important principle

The control plane should manage metadata and coordination, not replace local connector execution.

## Early design goal

Even if full edge orchestration is not implemented yet, the architecture should already anticipate:
- runtime registration
- heartbeat/liveness
- config delivery
- result return path

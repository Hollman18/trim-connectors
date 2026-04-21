# Edge Heartbeat and Registration

## Purpose

Define the minimum conceptual model for edge runtime presence and liveness.

## Registration

An edge runtime should be able to register with northbound platform/control-plane components using:
- runtime identity
- tenant/environment scope
- runtime version/build metadata
- declared capabilities/mode support

## Heartbeat

Heartbeat should convey at least:
- runtime liveness
- last successful contact time
- health summary
- optional connector workload summary

## Failure handling principle

Loss of heartbeat should not automatically imply loss of historical audit or sync evidence.

## Important rule

Heartbeat is about runtime liveness.
It is not the same as individual `ConnectionHealth`, though both may influence operator understanding.

# Edge Runtime

## Purpose

Define the target **edge / remote mode** for `trim-connectors`.

This mode is required for plant/OT scenarios where local network reachability, protocol locality, or operational isolation make remote-central execution impractical.

## Definition

Edge mode means:
- connector execution happens in a plant/local environment
- the runtime remains part of the same platform model as local mode
- the northbound contract stays logically consistent
- control/observability flows northbound to Trim/control-plane components

## Core principle

Edge mode is not a different connector platform.
It is a different deployment mode for the same connection-centric governed platform.

## Why edge mode exists

Typical reasons:
- OT networks not directly reachable from central systems
- serial/gateway/protocol locality
- security/network segmentation
- lower latency to local systems
- better resilience against WAN/cloud interruptions

## Target edge responsibilities

The edge runtime should be able to:
- execute test/discover/read/sync against local systems
- enforce tenant-scoped connection execution
- apply local policy checks based on centrally managed policy/config
- emit health/audit/heartbeat information northbound
- survive temporary upstream disconnects better than a purely central runtime

## What edge mode does not change

It does not change:
- connector definitions
- connection-centric model
- northbound semantics
- risk/approval concepts
- the distinction between Trim, trim-connectors, and Factory Ops Brain/OpenClaw
- the logical request flow defined by the minimum platform runtime; it changes execution location, not the platform contract

## Typical edge deployment shape

- plant-local edge runtime
- access to OT/plant networks
- northbound communication to Trim/control plane
- optional local buffering/state

## Important rule

A connection may eventually have a preferred runtime mode (`local` or `edge`), but the connection model and northbound contract must remain stable.

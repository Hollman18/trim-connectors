# Registry Status

## Current reality

`trim-connectors` is now a live catalog-driven platform with:
- shared Python core
- shared retry/backoff
- shared auth/config handling
- shared structured errors and logging
- manifest validation
- docs/manifests coverage validation
- broad multi-domain connector coverage
- large unit/contract suite

## What the registry means today

The registry is the canonical mapping between:
- `connector_id`
- Python entrypoint
- executable connector implementation

It is no longer just a scaffold artifact; it is part of operational catalog governance.

## What is expected from every registered connector
- valid manifest
- matching docs entry
- importable entrypoint
- coherent scope and maturity claim

## Important distinction
The repo contains a broader manifest catalog than the active registry.
That is intentional.

- `research` / `skeleton` connectors may be modeled in manifests/docs without being activated in `core/registry.py`
- implemented connectors are expected to be present in the registry and stay aligned with their manifest entrypoint

## What is still needed
- continued cleanup of narrative drift in older docs
- continued closure of `license_status=review`
- real-system validation evidence for promotion beyond local hardened states
- optional stronger automated checks around importability and registry↔manifest alignment

## Strategic status
The repo is now at the stage where the main bottleneck is no longer building scaffolds; it is prioritizing and executing real-environment validation with evidence.


## Runtime-facing baseline note
The registry/catalog should now be read together with `catalog-runtime-facing-baseline.md` to understand the active local baseline versus remaining real-world validation gap.

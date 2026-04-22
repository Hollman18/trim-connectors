# Runtime

Home of the executable local runtime foundation for governed connector execution.

## Canonical role in the repo
`runtime/` is no longer placeholder structure.
It is now part of the active baseline and contains:
- runtime configuration
- models
- services
- storage
- API surface
- edge/remote-local concepts
- readiness/preflight support
- operability and deployment support
- remote bootstrap support
- remote host readiness support
- remote node lifecycle support
- remote config/secret posture support
- remote diagnostics and troubleshooting support
- remote simulation coverage
- remote packaging support

## Current local maturity
The runtime now includes:
- uniform response envelopes
- local HTTP surface
- auth/authz and policy hooks
- run/evidence persistence
- connection lifecycle baseline
- edge identity / registration / heartbeat support
- readiness/preflight execution routes
- diagnostics and operability summaries
- deployment profiles and post-install checks
- remote bootstrap prepare/verify services with explicit checks and reasons
- remote host readiness classification with stronger host-oriented signals and summary output
- remote node lifecycle state transitions including registered/degraded/config-applied semantics and compact summaries
- remote config payloads, secret reference posture and config/security summaries
- remote diagnostics and troubleshooting views with next-step recommendations
- stronger negative-path simulation coverage for remote mode, including boundary enforcement and degraded readiness cases
- remote install runbook, install summary helpers and install next-step guidance

## Honest boundary
This runtime is very strong locally, but final production posture still depends on:
- real endpoints
- real credentials
- real deployment conditions
- real lab/pilot/field validation
- real remote installation and host behavior

## Maintenance rule
Treat this directory as canonical product/runtime code, not as historical execution residue.

# Install Hardening Checklists

## Purpose

Provide execution-oriented install hardening checklists that reduce avoidable rollout failure.

## Checklist A — Python/runtime readiness
- confirm supported Python major/minor version
- confirm package installation method
- confirm virtualenv/container strategy
- confirm system package prerequisites if any
- confirm importability test succeeds

## Checklist B — Driver/client readiness
- confirm driver/client package name and version
- confirm host-level installation path
- confirm environment variables / library paths if needed
- confirm 64-bit/32-bit and OS architecture alignment
- confirm connector can detect or reference the installed driver/client

## Checklist C — TLS/security readiness
- confirm CA/cert/key files if required
- confirm hostname validation expectations
- confirm wallet or trust-store assumptions where applicable
- confirm whether insecure bypasses are disallowed by default

## Checklist D — Network readiness
- confirm runtime host is the real execution host, not just the developer laptop
- confirm required ports/protocols are reachable from that host
- confirm proxy/gateway/router assumptions
- confirm DNS or endpoint naming conventions

## Checklist E — First smoke-test readiness
- confirm first bounded safe read target
- confirm credentials/roles/scopes minimum set
- confirm expected result shape
- confirm fallback/debug path if auth or network fails

## Rule

A connector family should not advance to real validation planning without the relevant checklist being satisfiable in principle.

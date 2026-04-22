# Stage 1 Preflight Checklist

## Purpose

Define the minimum preflight checks a future integrator should perform before attempting real deployment or validation.

## Universal checks
- confirm Python version and OS expectations
- confirm package importability for the connector family
- confirm network reachability assumptions
- confirm auth mode and secret source availability
- confirm TLS/certificate expectations if applicable
- confirm target system version/edition assumptions where known

## Driver/runtime-sensitive checks

### ODBC-backed families
- confirm ODBC driver installed on host
- confirm DSN/driver name/version availability
- confirm TLS requirements and trust chain expectations

### Native/runtime-sensitive DB or ERP families
- confirm vendor client/runtime presence if required
- confirm environment variables or library paths if needed
- confirm host architecture compatibility

### OPC / OT families
- confirm network reachability from the actual runtime host
- confirm certificates/security mode prerequisites
- confirm gateway/proxy assumptions where applicable
- confirm namespace/tag/object expectations for the first smoke test

### SaaS / API families
- confirm tenant/app registration existence
- confirm scopes/roles/API permissions
- confirm throttling/retry expectations
- confirm endpoint URLs by environment (prod/sandbox/impl)

## Evidence expectation

A real validation attempt should record which preflight checks passed and which were deferred or unavailable.

## Stage 1 goal

The goal is not perfect automation yet.
The goal is to reduce preventable failed validation attempts caused by hidden prerequisites.

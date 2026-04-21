# Edge Config and Secrets

## Purpose

Capture the minimum design direction for configuration and secret delivery to edge runtimes.

## Requirements

An edge runtime should eventually receive enough information to execute a tenant-scoped `ConnectionInstance` without changing the overall platform contract.

## Conceptual components

### Config delivery
- connection config payload
- profile/default resolution results
- policy-relevant execution constraints

### Secret delivery / resolution
- secrets must remain tenant-scoped
- edge runtime should not receive more secret material than necessary
- secret handling should preserve future rotation strategies

## Important rule

Edge mode should not create a different connection model.
It should only change where execution occurs and how config/secrets are delivered/resolved.

## Non-goal for this phase

This document does not force a final secret transport/storage mechanism yet.

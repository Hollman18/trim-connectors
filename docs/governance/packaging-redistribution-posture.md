# Packaging and Redistribution Posture

## Purpose

Clarify the difference between acceptable connector implementation posture and packaging/redistribution posture.

## Important principle

A connector can be acceptable to keep in the repo while still requiring caveats for deployment packaging or redistribution.

## Packaging posture types

### redistributable-likely
The connector usually relies on package/runtime assumptions that are compatible with normal repo-managed packaging flows.

### redistributable-with-caveat
The connector can usually be packaged, but deployment documentation must make important runtime assumptions explicit.

### host-installed-external-runtime
The connector depends materially on a host-installed driver, client, SDK, or runtime outside the repo's normal Python package flow.

### environment-specific-review
The connector may require environment-specific handling, legal review, or customer-specific packaging treatment before claiming repeatable distribution posture.

## Examples

### Typical redistributable-likely
- requests-based API connectors
- paho-mqtt based connectors
- Paramiko-based SFTP
- pure Python DB drivers where packaging assumptions are straightforward

### Typical redistributable-with-caveat
- OPC-style connectors where Python packaging is easy but deployment caveats are still significant
- PLC/OT connectors where the package is manageable but runtime environment assumptions are strong

### Typical host-installed-external-runtime
- pyodbc + host ODBC driver families
- runtime/client-backed DBs with external driver expectations
- some native/binding-heavy OT families

### Typical environment-specific-review
- connectors requiring customer- or vendor-specific packaging/legal treatment not yet normalized in the repo

## Rule

`approved-with-caveat` should normally imply one of:
- `redistributable-with-caveat`
- `host-installed-external-runtime`
- `environment-specific-review`

It should not be treated as frictionless packaging by default.

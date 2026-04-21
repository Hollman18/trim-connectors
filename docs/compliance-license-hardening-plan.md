# Compliance and License Hardening Plan

## Purpose

Turn license/compliance debt into a managed closure plan instead of a vague backlog.

## Problem statement

Many connectors are technically strong locally, but some still carry `license_status=review` or depend on libraries/SDKs whose redistribution, deployment, or operational use requires more explicit treatment.

## Goals

- reduce `review` status for high-priority connectors
- separate approved OSS dependencies from approved-with-caveat cases
- make proprietary SDK/driver caveats explicit
- prevent overpromotion of connectors with unresolved compliance ambiguity

## Required workstreams

### 1. Dependency-level review
For each main dependency / SDK family, capture:
- package / SDK name
- primary license
- whether the dependency is redistributable in normal packaging
- whether external vendor SDK install is required
- whether the connector should remain `review`, `approved-with-caveat`, or `approved`

### 2. Connector-level normalization
For priority connectors:
- update manifest `license_status`
- add explicit notes when caveats exist
- align docs/connectors/*.md with the real dependency/compliance posture

### 3. Promotion guardrail
No connector with unresolved important compliance ambiguity should be promoted to `production-ready`.

## Priority families

### First wave
- database connectors using official drivers or ODBC
- Kafka / RabbitMQ / SFTP / REST connectors
- OPC UA / MQTT families

### Second wave
- SAP families
- Snowflake
- OT libraries with special packaging or runtime caveats

### Third wave
- niche OT/proprietary SDK families
- connectors whose practical deployment requires vendor binaries, drivers, or contracts

## Expected outputs
- dependency compliance matrix
- reduced `review` footprint in high-value connectors
- stronger manifest notes for caveated connectors
- clearer repo-wide promotion discipline
- packaging/redistribution posture guidance
- repo-level implemented-vs-skeleton compliance closure clarity

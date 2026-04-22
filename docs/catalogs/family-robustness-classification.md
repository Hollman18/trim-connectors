# Family Robustness Classification

## Purpose

Make connector-family robustness more visible so that users and future integrators do not assume uniform real-world maturity across the full catalog.

## Principle

Breadth of catalog is valuable, but the catalog is not uniformly robust across all families.
Family-level classification helps preserve honesty and prioritize validation and rollout decisions.

## Proposed robustness tiers

### Tier A — Strong local foundation, high validation leverage
Characteristics:
- strong local implementation pattern
- low/medium deployment variability
- easier smoke-test path
- high reuse across customers

Typical families:
- PostgreSQL / MySQL / Oracle DB / MSSQL
- REST API / ServiceNow / Salesforce / Workday
- RabbitMQ / Kafka / SFTP
- OPC UA
- MQTT

### Tier B — Strong local foundation, deployment-dependent
Characteristics:
- good local implementation
- real deployment variability is material
- more environment-specific auth/topology/runtime dependencies

Typical families:
- SAP families
- Snowflake
- historian families
- Ignition / Sepasoft / AVEVA MES wrappers
- Beckhoff ADS
- Schneider / WinCC / factory platform wrappers

### Tier C — Honest but field-sensitive / infrastructure-sensitive
Characteristics:
- greater hardware/protocol/gateway/runtime variance
- stronger dependence on plant conditions and specialist validation
- lower certainty before lab/field proof

Typical families:
- EtherNet/IP
- IEC104 / DNP3 / IEC61850
- BACnet
- DLMS/COSEM
- PROFINET indirect/gateway patterns
- PROFIBUS gateway
- some proprietary DCS/SCADA specialized surfaces

## Usage

This classification should influence:
- validation priority
- rollout caution
- documentation caveats
- sales/claim discipline

## Operationalization

See also:
- `docs/family-robustness-scorecard.md`
- `docs/family-robustness-implementation.md`
- `docs/family-robustness-rollout-guidance.md`

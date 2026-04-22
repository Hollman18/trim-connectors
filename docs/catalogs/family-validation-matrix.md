# Family Validation Matrix

## Purpose

Operationalize real validation planning by connector family rather than only by isolated connector.

## Why family-based validation

Many connectors share deployment patterns, dependency realities, validation methods, and smoke-test logic.
Validating by family provides more leverage and helps scale the readiness program.

## Suggested family groups

### 1. Relational databases
Examples:
- PostgreSQL
- MySQL/MariaDB
- MSSQL
- Oracle Database
- SAP HANA

### 2. REST / SaaS / enterprise APIs
Examples:
- REST API
- Salesforce
- ServiceNow
- Workday
- Oracle NetSuite
- Oracle EBS

### 3. Messaging / integration middleware
Examples:
- RabbitMQ
- Apache Kafka
- Google Pub/Sub
- SFTP

### 4. Industrial OPC-style families
Examples:
- OPC UA
- OPC UA HA
- WinCC
- Kepware OPC Server
- FactoryTalk Linx
- Schneider EcoStruxure OPC UA-facing patterns

### 5. Historian / industrial data APIs
Examples:
- OSIsoft PI
- PI AF
- AVEVA Historian
- Canary Historian
- GE Proficy Historian
- Ignition Tag Historian

### 6. PLC / field OT direct families
Examples:
- Modbus TCP/RTU
- Siemens S7
- Omron FINS
- Beckhoff ADS
- Mitsubishi MC
- EtherNet/IP

### 7. Specialist OT / utility / gateway families
Examples:
- DNP3
- IEC104
- IEC61850
- DLMS/COSEM
- BACnet
- PROFINET
- PROFIBUS gateway

## Suggested fields per family
- business priority
- validation leverage
- dependency/runtime sensitivity
- lab feasibility
- pilot feasibility
- field risk
- recommended first smoke-test pattern
- recommended evidence owner

## Suggested first-wave candidates
- relational databases
- REST/SaaS APIs
- RabbitMQ / Kafka / SFTP
- OPC UA
- MQTT

## Operationalization

See also:
- `docs/family-validation-scorecard.md`
- `docs/family-smoke-test-profiles.md`
- `docs/family-validation-evidence-checklist.md`
- `docs/family-validation-execution-order.md`

## Suggested second-wave candidates
- historian families
- SAP families
- selected MES wrappers
- Beckhoff ADS / Siemens S7 / Modbus families

## Suggested third-wave candidates
- highly deployment-dependent OT/utility/gateway families

# Stage 1 Priority Families

## Purpose

Identify the most important connector families to use as the first realism-hardening targets for compliance and dependency work.

## First priority families

### Relational databases
Reasons:
- high customer frequency
- strong validation leverage
- repeated deployment pattern
- dependency/runtime clarity is achievable

Examples:
- PostgreSQL
- MySQL/MariaDB
- MSSQL
- Oracle Database
- SAP HANA

### REST / SaaS / enterprise APIs
Reasons:
- high commercial value
- comparatively strong local foundations
- strong opportunity to clarify auth/runtime/deployment expectations

Examples:
- REST API
- Salesforce
- ServiceNow
- Workday
- Oracle NetSuite
- Oracle EBS

### Messaging / integration middleware
Reasons:
- strong cross-customer reuse
- relatively bounded runtime expectations
- good leverage for smoke-test planning

Examples:
- RabbitMQ
- Apache Kafka
- Google Pub/Sub
- SFTP

### OPC-style industrial access
Reasons:
- strategically valuable OT family
- clearer contrast between low-friction and deployment-dependent cases

Examples:
- OPC UA
- OPC UA HA
- Kepware OPC Server
- Siemens WinCC
- FactoryTalk Linx

## Second priority families
- historian families
- SAP specialized families
- Beckhoff ADS / Siemens S7 / Modbus families

## Third priority families
- utility / specialty OT protocols
- highly deployment-dependent gateway families
- proprietary-specialized platform surfaces

## Stage 1 rule

Priority families should be improved first where one clarification can benefit multiple connectors and future real validation work.

# Stage 1 Dependency Reality Matrix

## Purpose

Make dependency reality visible for the first execution stage so future integrators understand what is easy, what is sensitive, and what must be checked before real deployment.

## Dependency classes

### Class A — Pure / mostly pure Python
Examples:
- `requests`
- `pika`
- `paramiko`
- `PyMySQL`
- `redis`

Typical implications:
- easier packaging
- fewer host-level surprises
- still subject to auth/TLS/network realities

### Class B — Python package + host driver/runtime
Examples:
- `pyodbc`
- `snowflake-connector-python`
- `python-snap7`
- `hdbcli`
- `oracledb`

Typical implications:
- Python import alone is not sufficient
- host runtime/driver presence matters
- version/OS constraints matter more

### Class C — SDK / native / specialist binding sensitive
Examples:
- SAP RFC SDK-related connectors
- `c104`
- `pyiec61850`
- some vendor-specific OT bindings

Typical implications:
- installability is environment-sensitive
- packaging may differ strongly by host
- lab and edge deployment assumptions must be explicit

## Priority family view

| Family | Typical class | Key reality |
|---|---|---|
| PostgreSQL / MySQL | A-B | often straightforward, but TLS/auth/runtime expectations still matter |
| MSSQL / AVEVA Historian | B | ODBC driver availability is a first-class deployment dependency |
| Oracle Database | B | driver/runtime mode and environment details matter |
| SAP HANA | B-C | client runtime expectations must be explicit |
| REST / SaaS APIs | A | easiest packaging class, but auth/scopes/tenant realities dominate |
| RabbitMQ / SFTP | A | good first-wave validation families |
| Kafka | B | client/runtime expectations are still manageable but not as frictionless as pure requests-based connectors |
| OPC UA family | A-B | package install can be easy, deployment reality still depends heavily on endpoint security and plant network conditions |
| Siemens S7 / Beckhoff ADS / Modbus families | B-C depending on library and host | often stronger runtime sensitivity than enterprise/API families |

## Stage 1 rule

Future documentation should never imply that "importable" means "ready for repeated deployment".
Dependency reality must describe both package-level and host-level assumptions.

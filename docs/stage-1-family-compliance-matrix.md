# Stage 1 Family Compliance Matrix

## Purpose

Provide an operational compliance and dependency-reality matrix for the first-priority connector families in Stage 1.

## Interpretation guide

### License posture buckets
- `approved-likely`: dependency family is usually acceptable under repo policy, though connector notes may still matter
- `approved-with-caveat-likely`: generally usable but may depend on external drivers/SDK/runtime caveats
- `review-required`: should remain under explicit review until clarified at family or connector level
- `blocked-risk`: do not assume acceptable packaging/redistribution until explicitly cleared

### Deployment reality buckets
- `low-friction`: usually easy to install/ship repeatedly
- `driver-sensitive`: depends on host drivers or runtime layers
- `sdk-sensitive`: depends on external SDK or vendor runtime assumptions
- `deployment-dependent`: technically reasonable but highly variable by customer environment

## Priority family matrix

| Family | Representative connectors | Typical dependency pattern | License posture | Deployment reality | Main reasons |
|---|---|---|---|---|---|
| Relational databases (open drivers) | `postgresql`, `mysql_mariadb`, `oracle_database` | Python package + DB driver | `review-required` -> target move to clearer states | `driver-sensitive` | DB auth/TLS/runtime differences; driver/runtime expectations must be explicit |
| Relational databases (ODBC-backed) | `mssql`, `aveva_historian` | `pyodbc` + host ODBC driver | `approved-with-caveat-likely` | `driver-sensitive` | host ODBC driver installation and versioning matter materially |
| SAP HANA | `sap_hana` | `hdbcli` | `review-required` | `sdk-sensitive` | official SAP client/runtime expectations and deployment caveats must stay explicit |
| REST / SaaS APIs | `rest_api`, `salesforce`, `servicenow`, `workday`, `oracle_netsuite`, `oracle_ebs` | mostly `requests` + auth libs | `approved-likely` or `review-required` per connector | `low-friction` to `deployment-dependent` | packaging is often easy, but tenant/auth/permission/topology vary strongly |
| Messaging / middleware | `rabbitmq`, `apache_kafka`, `google_pubsub`, `sftp` | `pika`, `confluent-kafka`, Google libs, `paramiko` | mixed: `approved-likely` / `review-required` | `low-friction` to `deployment-dependent` | installability varies from simple Python to broker/client-native assumptions |
| OPC-style industrial | `opcua`, `opcua_ha`, `kepware_opc_server`, `siemens_wincc`, `factorytalk_linx` | mostly `asyncua` | `review-required` | `deployment-dependent` | package install is often easy, but certificates, endpoint security, namespaces, and plant reachability vary materially |

## Early normalization targets

### Highest-value family-level clarifications
1. `requests`-based enterprise/API connectors should be normalized aggressively where licensing is straightforward.
2. `pyodbc`-backed families should be marked explicitly as host-driver-sensitive rather than ambiguously reviewed.
3. `asyncua`-based OPC-style families should be treated as deployment-dependent rather than falsely low-friction.
4. `hdbcli`, `oracledb`, `snowflake-connector-python`, `python-snap7`, `pycomm3`, `pyads`, `c104`, `pyiec61850` should each have explicit family caveat language where applicable.

## Stage 1 expectation

This matrix is not the final legal review artifact.
It is the operational family-level view needed to reduce ambiguity and prioritize concrete closure work.

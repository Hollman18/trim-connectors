# sap_hana

- Category: databases
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: hdbcli

## Purpose
Read-only Trim connector for SAP HANA using the official Python DB-API driver from the SAP HANA Client (`hdbcli`).

## Why this runtime
Python is the right fit for this repo because the connector contract, tests and surrounding infra are already Python-native. `hdbcli` is the practical choice because it is SAP's maintained Python DB-API implementation, supports parameter binding and enterprise connection options such as encryption and certificate validation.

## Capabilities
- `connect`
- `test`
- `read`
- `discover`
- dry-run configuration validation
- parameterized raw SQL
- structured read-only SELECT builder
- TLS/encryption options
- retry + structured error mapping

## Minimal config
```json
{
  "host": "hana.example.internal",
  "port": 39015,
  "user": "TRIM_READER",
  "password": "env:HANA_PASSWORD"
}
```

## Recommended secure config
```json
{
  "host": "hana.example.internal",
  "port": 443,
  "user": "TRIM_READER",
  "password": "env:HANA_PASSWORD",
  "current_schema": "PLANT",
  "connect_timeout": 10,
  "communication_timeout": 30,
  "encrypt": true,
  "ssl_validate_certificate": true,
  "ssl_trust_store": "/etc/ssl/certs/hana-ca.pem",
  "ssl_hostname_in_certificate": "hana.example.internal",
  "readonly": true,
  "autocommit": false,
  "discover_limit": 100
}
```

## Safety posture
This connector intentionally stays on the safe side:
- only read-only SQL is accepted
- comments and multi-statement SQL are rejected in hardened raw-SQL mode
- structured selects use identifier quoting and positional parameter binding
- mutating / imperative statements such as `INSERT`, `UPDATE`, `DELETE`, `DROP`, `CALL`, `MERGE`, `UPSERT`, `IMPORT`, `EXPORT`, `BACKUP`, `RESTORE`, `SET SCHEMA` and `SELECT ... INTO ...` are blocked
- discovery is limited and focused on system catalog views

## Notes
- Real validation still requires a real SAP HANA endpoint, real credentials, real permissions and real catalog objects.
- Common HANA ports vary by deployment: HANA Cloud often uses `443`; on-prem tenant/system DB ports depend on the SAP instance layout.
- If the environment uses a private CA, provide the trust store and enable certificate validation.

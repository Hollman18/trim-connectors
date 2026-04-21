# oracle_database

- Category: databases
- Status: implemented locally / hardened
- Auth: credentials (username/password), DSN or host/service_name/sid
- Recommended library: python-oracledb (`oracledb`)

## Purpose
Read-oriented Oracle Database connector for enterprise and industrial environments. It is implemented locally with safe read guardrails, dry-run validation, health testing, and metadata discovery against Oracle catalog views that are commonly accessible to read users.

## Runtime decision
`python-oracledb` is the most reasonable choice for this repo:
- official Oracle-supported Python driver
- supports thin mode without requiring Oracle Instant Client for the common case
- can also use thick mode when environments need Oracle Client features, wallets, or compatibility tuning
- supports standard username/password authentication, DSNs, Easy Connect/TNS-style connectivity, TCPS, wallets, and DB-API parameter binding
- avoids relying on deprecated `cx_Oracle` for new work

Practical repo choice:
- default to **thin mode** for easier local installation and CI
- allow **optional thick mode** when a real deployment requires Oracle Client libraries

## Security posture
- raw SQL is restricted to read-only prefixes (`SELECT`, `WITH`, `EXPLAIN`)
- rejects mutating SQL (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, `GRANT`, `REVOKE`, PL/SQL blocks, `CALL`, etc.)
- rejects SQL comments in raw mode to avoid ambiguous or obfuscated statements
- rejects multi-statement batches
- rejects `FOR UPDATE`
- blocks high-risk Oracle packages/functions in hardened mode (`DBMS_LOCK.SLEEP`, `DBMS_SESSION.SLEEP`, `DBMS_SQL.PARSE`, `DBMS_UTILITY.EXEC_DDL_STATEMENT`, `UTL_HTTP`, `UTL_TCP`, `UTL_FILE`, `DBMS_SCHEDULER`, etc.)
- supports parameterized SQL (`params` / `named_params`) and structured SELECT reads (`schema/table/columns/where/order_by/limit`)
- supports TCPS-related settings such as wallet location and DN matching
- discovery is scoped to objects visible through `ALL_TAB_COLUMNS` / `ALL_OBJECTS`, and can be narrowed with `discover_schemas`

## Minimal config
```json
{
  "host": "oracle-db.internal",
  "port": 1521,
  "service_name": "XEPDB1",
  "username": "trim_reader",
  "password": "env:ORACLE_PASSWORD"
}
```

## DSN config
```json
{
  "dsn": "(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST=oracle-db.internal)(PORT=1521))(CONNECT_DATA=(SERVICE_NAME=XEPDB1)))",
  "username": "trim_reader",
  "password": "env:ORACLE_PASSWORD"
}
```

## TCPS / wallet-oriented config
```json
{
  "host": "oracle-db.internal",
  "port": 2484,
  "protocol": "tcps",
  "service_name": "XEPDB1",
  "username": "trim_reader",
  "password": "env:ORACLE_PASSWORD",
  "wallet_location": "/etc/trim/oracle/wallet",
  "ssl_server_dn_match": true,
  "ssl_server_cert_dn": "CN=oracle-db.internal,OU=DB,O=Example Corp,L=Medellin,ST=Antioquia,C=CO"
}
```

## Optional thick mode config
```json
{
  "host": "oracle-db.internal",
  "port": 1521,
  "service_name": "XEPDB1",
  "username": "trim_reader",
  "password": "env:ORACLE_PASSWORD",
  "thick_mode": true,
  "thick_lib_dir": "/opt/oracle/instantclient_23_5",
  "config_dir": "/etc/trim/oracle/network/admin"
}
```

## Recommended production config
```json
{
  "host": "oracle-db.internal",
  "port": 1521,
  "service_name": "XEPDB1",
  "username": "trim_reader",
  "password": "env:ORACLE_PASSWORD",
  "connect_timeout": 20,
  "transport_connect_timeout": 20,
  "retry_count": 0,
  "retry_delay": 1,
  "expire_time": 5,
  "stmtcachesize": 20,
  "arraysize": 200,
  "prefetchrows": 200,
  "fetch_lobs_as_strings": true,
  "current_schema": "TRIM_READ",
  "discover_limit": 100,
  "discover_schemas": ["TRIM_READ"]
}
```

## Read examples
### 1. Parameterized SQL
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM trim_read.assets WHERE line_id = :1 FETCH FIRST 100 ROWS ONLY",
    "params": ["LINE-01"]
})
```

### 2. Named parameters
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM trim_read.assets WHERE asset_id = :asset_id",
    "named_params": {"asset_id": "A-1"}
})
```

### 3. Structured select
```python
payload = connector.read({
    "schema": "TRIM_READ",
    "table": "ASSETS",
    "columns": ["ASSET_ID", "STATUS", "UPDATED_AT"],
    "where": {"LINE_ID": "LINE-01", "RETIRED_AT": null},
    "order_by": [{"column": "UPDATED_AT", "direction": "DESC"}],
    "limit": 100
})
```

### 4. Dry run
```python
payload = connector.read({
    "dry_run": true,
    "sql": "SELECT 1 AS ok FROM dual"
})
```

## Test behavior
`test()` runs a lightweight query against `dual` using `SYS_CONTEXT('USERENV', ...)` to validate that the session is usable without assuming access to privileged views like `V$VERSION`.

## Discover behavior
`discover()` queries:
- `ALL_TAB_COLUMNS`
- `ALL_OBJECTS`

This is an intentionally honest stance:
- it discovers objects the current principal can actually see
- it does **not** claim full database-wide catalog coverage without the needed permissions
- `discover_schemas` can narrow discovery to specific owners for cleaner and safer enumeration

## Common errors
- `oracledb` not installed
- wrong host/service/SID/DSN
- listener/service resolution errors
- invalid username/password or locked/expired account
- TCPS wallet or DN mismatch issues
- insufficient permissions on `ALL_TAB_COLUMNS` / `ALL_OBJECTS`
- query rejected by read-only guardrails

## Honest maturity statement
This connector is strong locally and suitable for implementation-complete local validation. It should **not** be marketed as production-proven until it is exercised against a real Oracle Database instance with real credentials, real network/TLS settings, real schemas/tables, and real read permissions.

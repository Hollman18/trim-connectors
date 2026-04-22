# mssql

- Category: databases
- Runtime: python
- Auth: credentials
- Recommended library/SDK: pyodbc + ODBC Driver 18 for SQL Server
- License status: approved-with-caveat
- Local maturity: implementation-complete, real-instance validation pending

## Runtime decision
Chosen runtime: **Python with `pyodbc`**.

Why this path was chosen:
- most common and realistic SQL Server access path in Python
- aligns with Microsoft-supported ODBC drivers
- supports SQL auth, DSN usage, and token-based patterns
- practical to test locally with mocked driver boundaries even when no real SQL Server instance is available

Why not claim more:
- `pyodbc` still depends on a system ODBC driver, so real connectivity cannot be guaranteed without the deployment environment
- integrated auth / AD-specific flows can vary by OS and driver setup

## Implemented locally
- config normalization for host/port/database/user/password/DSN/driver/TLS/timeouts
- dry-run connect path
- actual connect path through `pyodbc.connect(...)`
- retry-wrapped connect/read/test operations
- structured logging with sensitive-field redaction from core logging
- read-only SQL guardrails
- structured `SELECT TOP N` reads with parameterized predicates
- raw SQL reads with positional params only
- `test()` query for connection identity/version sanity
- `discover()` using `INFORMATION_SCHEMA.TABLES` + `INFORMATION_SCHEMA.COLUMNS`
- unit tests for config, auth modes, query safety, read/test/discover behavior, and token packing

## Supported configuration patterns
### SQL authentication
- `host`
- `port`
- `database`
- `user`
- `password`

### DSN
- `dsn`
- optional `database`
- optional credentials depending on DSN setup

### Trusted connection
- `trusted_connection=true`
- honest caveat: depends on host environment / driver support

### Access token
- `access_token`
- useful for Azure SQL when token acquisition happens outside the connector

## Safety posture
This connector is intentionally read-only.

Rejected classes include:
- DML/DDL
- multi-statement batches
- SQL comments in raw mode
- locking hints
- administrative and external-access features (`xp_cmdshell`, `sp_configure`, `OPENROWSET`, `WAITFOR`, etc.)

This keeps claims responsible and avoids pretending to be a fully safe arbitrary SQL executor.

## Real-world prerequisites still required
- reachable SQL Server / Azure SQL endpoint
- valid credentials / token / integrated-auth environment
- installed ODBC SQL Server driver (example: `msodbcsql18`)
- permissions for database connect and metadata/data access

## Recommended validation when a real instance exists
1. verify `pyodbc` imports and ODBC driver is visible
2. run connector `connect()` with `dry_run=false`
3. run `test()`
4. run `discover()` against a low-risk database
5. run structured reads against known small tables
6. confirm TLS and certificate posture match environment expectations

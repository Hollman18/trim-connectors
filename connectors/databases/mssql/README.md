# mssql

- Category: databases
- Status: local complete pending real validation
- Auth: credentials
- Runtime: python
- Recommended library: pyodbc + ODBC Driver 18 for SQL Server

## Purpose
Read data safely from Microsoft SQL Server / Azure SQL using a locally implementable Python path that is realistic for production hardening: `pyodbc` on top of Microsoft's ODBC driver stack.

This connector is implemented locally for:
- connection config normalization
- connection/test/read/discover flows
- retries and structured logging
- read-only SQL guardrails
- dry-run validation
- manifest/config/docs/test coverage

What is **not** claimed without a real environment:
- successful login to your SQL Server instance
- schema/table coverage in your environment
- permissions on `INFORMATION_SCHEMA`
- driver installation on every target host

## Why pyodbc
`pyodbc` is the most realistic default here because it is widely used with SQL Server, works with Microsoft's actively supported ODBC drivers, supports SQL authentication and token-based login patterns, and is practical in Python-centric environments.

Tradeoff: it needs an OS-level ODBC driver (for example `msodbcsql18`). That is acceptable for this repo because the connector can still be fully implemented and locally tested with a mocked driver, while keeping the only unavoidable debt in the real environment.

## Supported auth/config patterns
1. SQL authentication
2. ODBC DSN-based connection
3. `trusted_connection=true` when the host environment actually supports it
4. `access_token` for Azure SQL / Entra-backed flows when the caller already obtained the token

## Minimal config
```json
{
  "host": "sql.example.internal",
  "port": 1433,
  "database": "plant",
  "user": "trim_reader",
  "password": "env:SQL_SERVER_PASSWORD"
}
```

## More complete config
```json
{
  "host": "sql.example.internal",
  "port": 1433,
  "database": "plant",
  "user": "trim_reader",
  "password": "env:SQL_SERVER_PASSWORD",
  "driver": "ODBC Driver 18 for SQL Server",
  "encrypt": true,
  "trust_server_certificate": false,
  "login_timeout": 20,
  "query_timeout": 60,
  "discover_limit": 100,
  "application_name": "trim-mssql-connector",
  "readonly": true,
  "autocommit": false,
  "mars": false
}
```

## DSN example
```json
{
  "dsn": "TrimSqlProd",
  "database": "plant",
  "user": "trim_reader",
  "password": "env:SQL_SERVER_PASSWORD"
}
```

## Access token example
```json
{
  "host": "myserver.database.windows.net",
  "database": "plant",
  "access_token": "env:AZURE_SQL_ACCESS_TOKEN",
  "encrypt": true,
  "trust_server_certificate": false
}
```

## Read behavior
The connector supports two read modes:

### 1. Structured select
Provide `table`, optional `schema`, `columns`, `where`, `order_by`, and `limit`.

Example:
```json
{
  "schema": "dbo",
  "table": "assets",
  "columns": ["asset_id", "status"],
  "where": {"line_id": "LINE-01"},
  "order_by": [{"column": "asset_id", "direction": "DESC"}],
  "limit": 50
}
```

### 2. Raw SQL
Provide a single read-only statement plus positional `params`.

Example:
```json
{
  "sql": "SELECT asset_id, status FROM dbo.assets WHERE line_id = ?",
  "params": ["LINE-01"]
}
```

## Safety posture
Allowed:
- `SELECT`
- `WITH ... SELECT`
- read-only query execution with positional parameters
- structured table reads
- limited metadata discovery

Rejected intentionally:
- multi-statement SQL
- SQL comments in raw mode
- DML/DDL (`INSERT`, `UPDATE`, `DELETE`, `DROP`, etc.)
- administrative / external-access patterns like `xp_cmdshell`, `sp_configure`, `OPENROWSET`, `OPENDATASOURCE`, `WAITFOR`
- locking hints like `XLOCK`, `TABLOCKX`, `UPDLOCK`, `HOLDLOCK`
- named params in raw SQL mode

This is a conservative reader, not a general-purpose SQL execution engine.

## Test action
`test()` runs:
```sql
SELECT DB_NAME() AS database_name, SUSER_SNAME() AS login_name, @@SERVERNAME AS server_name, @@VERSION AS server_version
```

## Discover action
`discover()` queries `INFORMATION_SCHEMA.TABLES` and `INFORMATION_SCHEMA.COLUMNS` and groups results by database/schema/table.

Expected real-world dependency:
- the login must have metadata visibility for the target database

## Operational notes
- TLS is on by default via `encrypt=true`
- `trust_server_certificate=false` by default for safer posture
- `query_timeout` is applied at the connection object when supported by `pyodbc`
- retries are intended for transient connection/read failures, not for config/auth mistakes
- dry-run mode validates config and query shaping without loading the driver or opening a socket

## Environment debt that can remain
Only these items should remain unresolved after local work:
- reachable SQL Server / Azure SQL host
- valid credentials or token
- installed ODBC driver on the target machine if not already present
- permissions to connect and read metadata/data from real schemas

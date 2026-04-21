# postgresql

- Category: databases
- Status: hardened
- Auth: credentials / DSN
- Recommended library: psycopg (psycopg3; `psycopg[c]` preferred in production, `psycopg[binary]` acceptable for easier deployment)

## Purpose
Read-only PostgreSQL connector for industrial and enterprise environments. It supports secure connection setup, parameterized reads, dry-run validation, lightweight health testing, and catalog discovery through `information_schema`.

## Library viability
`psycopg` is a solid choice here:
- actively maintained PostgreSQL adapter for modern Python
- supports PostgreSQL 10+
- supports TLS/libpq features required in enterprise deployments
- supports parameter binding and prepared statement controls
- can run as pure Python, binary package, or locally compiled C/libpq-backed install

Operational note:
- for production, prefer `psycopg[c]` when you want system-managed `libpq/libssl` updates
- use `prepare_threshold: null` if you run behind PgBouncer or similar middleware and want to avoid prepared statement/session surprises

## Security posture
- defaults to read-only transaction mode via connection `options`
- rejects mutating SQL (`INSERT`, `UPDATE`, `DELETE`, `DROP`, etc.)
- rejects multi-statement SQL batches
- rejects raw SQL comments to avoid ambiguous/obfuscated query text in hardened mode
- blocks `SELECT ... INTO ...` and row-locking clauses such as `FOR UPDATE` / `FOR SHARE`
- blocks high-risk server-side file/system/network/control functions (`pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `pg_stat_file`, `pg_sleep`, `pg_terminate_backend`, `lo_import`, `lo_export`, `dblink_connect`, etc.)
- supports parameterized `sql + params` or a structured `table/columns/where/order_by/limit` read path
- supports TLS-related connection parameters (`sslmode`, `sslrootcert`, `sslcert`, `sslkey`)
- enforces `sslcert` + `sslkey` pairing for client-certificate auth
- validates `search_path` before injecting it into libpq connection options
- sets statement timeout by default

## Minimal config
```json
{
  "host": "db.example.internal",
  "port": 5432,
  "dbname": "plant",
  "user": "trim_reader",
  "password": "env:POSTGRES_PASSWORD"
}
```

## DSN config
```json
{
  "dsn": "env:TRIM_POSTGRES_DSN",
  "sslmode": "verify-full",
  "sslrootcert": "/etc/ssl/certs/postgres-ca.pem"
}
```

## Recommended production config
```json
{
  "host": "db.example.internal",
  "port": 5432,
  "dbname": "plant",
  "user": "trim_reader",
  "password": "env:POSTGRES_PASSWORD",
  "connect_timeout": 10,
  "statement_timeout_ms": 30000,
  "sslmode": "verify-full",
  "sslrootcert": "/etc/ssl/certs/postgres-ca.pem",
  "application_name": "trim-postgresql-connector",
  "readonly": true,
  "autocommit": true,
  "prepare_threshold": null,
  "discover_limit": 100
}
```

## Read examples
### 1. Parameterized SQL
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM public.assets WHERE line_id = %s LIMIT %s",
    "params": ["LINE-01", 100]
})
```

### 2. Structured select
```python
payload = connector.read({
    "schema": "public",
    "table": "assets",
    "columns": ["asset_id", "status", "updated_at"],
    "where": {"line_id": "LINE-01", "retired_at": None},
    "order_by": [{"column": "updated_at", "direction": "DESC"}],
    "limit": 100
})
```

### 3. Dry run
```python
payload = connector.read({
    "dry_run": True,
    "sql": "SELECT 1 AS ok"
})
```

## Discover
`discover()` groups schemas/tables/views and columns from `information_schema`. This is intended for metadata discovery, not full data extraction.

## Common errors
- driver missing (`psycopg` not installed)
- TLS verification requirements incomplete (`sslrootcert` missing for `verify-full` / `verify-ca`)
- client-certificate configuration incomplete (`sslcert` without `sslkey`, or vice versa)
- authentication or role failure
- insufficient permissions on target tables or `information_schema`
- query rejected because it is not read-only or calls a restricted server-side function

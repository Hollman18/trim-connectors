# mysql_mariadb

- Category: databases
- Status: hardened
- Auth: credentials
- Recommended library: PyMySQL

## Purpose
Read-only MySQL / MariaDB connector for Trim with hardened local behavior: secure config validation, TLS options, parameterized reads, dry-run validation, lightweight health testing, and discovery through `information_schema`.

## Library viability
`PyMySQL` is the most practical choice here:
- pure Python, easy local setup and testing
- permissive packaging and simple deployment
- supports standard MySQL protocol login, TLS knobs, timeouts, parameter binding, and catalog reads
- reasonable compatibility target for many MySQL and MariaDB environments

Honest caveat:
- MySQL and MariaDB are close, but not identical
- final compatibility still depends on the real server version, auth plugin, proxy/managed service behavior, and privileges

## Security posture
- defaults to hardened read-only behavior
- rejects mutating SQL (`INSERT`, `UPDATE`, `DELETE`, `REPLACE`, `DROP`, etc.)
- rejects multi-statement SQL batches
- rejects raw SQL comments in hardened mode
- blocks `FOR UPDATE`, `LOCK IN SHARE MODE`, `INTO OUTFILE`, `INTO DUMPFILE`
- blocks high-risk file/locking/sleep functions such as `LOAD_FILE()`, `SLEEP()`, `BENCHMARK()`, `GET_LOCK()`
- supports parameterized raw SQL or structured `table/columns/where/order_by/limit` reads
- validates TLS combinations (`ssl_ca`, `ssl_cert`, `ssl_key`, verification flags, `tls_versions`)
- blocks custom `init_command` in hardened mode

## Minimal config
```json
{
  "host": "db.example.internal",
  "port": 3306,
  "database": "plant",
  "user": "trim_reader",
  "password": "env:MYSQL_PASSWORD"
}
```

## Recommended config
```json
{
  "host": "db.example.internal",
  "port": 3306,
  "database": "plant",
  "user": "trim_reader",
  "password": "env:MYSQL_PASSWORD",
  "connect_timeout": 10,
  "read_timeout": 30,
  "write_timeout": 30,
  "charset": "utf8mb4",
  "readonly": true,
  "autocommit": true,
  "ssl_verify_cert": true,
  "ssl_verify_identity": true,
  "ssl_ca": "/etc/ssl/certs/mysql-ca.pem",
  "discover_limit": 100
}
```

## Read examples
### 1. Parameterized SQL
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM assets WHERE line_id = %s LIMIT %s",
    "params": ["LINE-01", 100]
})
```

### 2. Structured select
```python
payload = connector.read({
    "schema": "plant",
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
    "dry_run": true,
    "sql": "SELECT 1 AS ok"
})
```

## Discover
`discover()` groups schemas/tables/views and columns from `information_schema`. This is intended for metadata discovery, not for dumping full datasets.

## Common errors
- driver missing (`PyMySQL` not installed)
- TLS verification requirements incomplete (`ssl_ca` missing when verification is enabled)
- client-certificate configuration incomplete (`ssl_cert` without `ssl_key`, or vice versa)
- authentication or auth-plugin failure
- insufficient permissions on target tables or `information_schema`
- query rejected because it is not read-only or calls a restricted function/clause

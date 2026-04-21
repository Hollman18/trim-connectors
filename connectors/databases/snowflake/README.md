# snowflake

- Category: databases
- Status: implemented locally / hardened
- Auth: credentials, key-pair, OAuth, external browser SSO (driver-supported)
- Recommended library: snowflake-connector-python

## Purpose
Read-oriented Snowflake connector for enterprise analytics environments with strong local implementation, safe query posture, dry-run validation, health testing, and scoped metadata discovery.

## Library viability
`snowflake-connector-python` is the pragmatic choice for this repo:
- official Python DB-API connector from Snowflake
- supports standard account-based connection flows
- supports password auth, key-pair auth, OAuth, MFA-related flows, and browser-based SSO handled by the driver
- supports session parameters, connection/network timeout controls, OCSP-related settings, and DB-API parameter binding
- avoids inventing a custom HTTP layer for a platform that already has an official maintained client

## Security posture
- defaults to the official Snowflake TLS-enabled connector path
- keeps OCSP checking enabled by default (`insecure_mode: false`)
- rejects mutating SQL (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `COPY`, `PUT`, `GET`, `DROP`, `ALTER`, `CREATE`, `CALL`, etc.)
- rejects multiple SQL statements in one raw execution
- rejects SQL comments in raw mode to avoid ambiguous/obfuscated query text
- blocks `EXECUTE IMMEDIATE` and `SYSTEM$...` procedural/system-function patterns in hardened raw mode
- supports parameterized SQL (`params` / `named_params`) and structured select reads (`database/schema/table/columns/where/order_by/limit`)
- discovery is intentionally scoped to configured databases instead of pretending safe account-wide enumeration without explicit scope

## Minimal password config
```json
{
  "account": "myorg-myaccount",
  "user": "trim_reader",
  "password": "env:SNOWFLAKE_PASSWORD",
  "warehouse": "COMPUTE_WH",
  "database": "ANALYTICS",
  "schema": "PUBLIC"
}
```

## Key-pair config
```json
{
  "account": "myorg-myaccount",
  "user": "trim_service",
  "private_key_file": "/etc/trim/snowflake/rsa_key.p8",
  "private_key_file_pwd": "env:SNOWFLAKE_KEY_PASSPHRASE",
  "warehouse": "COMPUTE_WH",
  "database": "ANALYTICS",
  "schema": "PUBLIC",
  "role": "TRIM_READER"
}
```

## OAuth config
```json
{
  "account": "myorg-myaccount",
  "user": "trim_reader",
  "authenticator": "oauth",
  "token": "env:SNOWFLAKE_OAUTH_TOKEN",
  "warehouse": "COMPUTE_WH",
  "database": "ANALYTICS",
  "schema": "PUBLIC"
}
```

## Recommended production config
```json
{
  "account": "myorg-myaccount",
  "user": "trim_reader",
  "password": "env:SNOWFLAKE_PASSWORD",
  "warehouse": "COMPUTE_WH",
  "database": "ANALYTICS",
  "schema": "PUBLIC",
  "role": "TRIM_READER",
  "application": "trim-snowflake-connector",
  "login_timeout": 20,
  "network_timeout": 60,
  "socket_timeout": 60,
  "validate_default_parameters": true,
  "paramstyle": "pyformat",
  "client_session_keep_alive": false,
  "discover_limit": 100,
  "discover_databases": ["ANALYTICS"],
  "session_parameters": {
    "QUERY_TAG": "trim-snowflake-connector"
  }
}
```

## Read examples
### 1. Parameterized SQL
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM ANALYTICS.PUBLIC.ASSETS WHERE line_id = %s LIMIT %s",
    "params": ["LINE-01", 100]
})
```

### 2. Named parameters
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM ANALYTICS.PUBLIC.ASSETS WHERE asset_id = %(asset_id)s",
    "named_params": {"asset_id": "A-1"}
})
```

### 3. Structured select
```python
payload = connector.read({
    "database": "ANALYTICS",
    "schema": "PUBLIC",
    "table": "ASSETS",
    "columns": ["ASSET_ID", "STATUS", "UPDATED_AT"],
    "where": {"LINE_ID": "LINE-01", "RETIRED_AT": None},
    "order_by": [{"column": "UPDATED_AT", "direction": "DESC"}],
    "limit": 100
})
```

## Discover
`discover()` queries `<database>.INFORMATION_SCHEMA.TABLES` and `<database>.INFORMATION_SCHEMA.COLUMNS`.

Important scope note:
- if `discover_databases` is set, the connector will enumerate those databases only
- otherwise it uses configured `database`
- if neither is set, discovery returns a scoped hint instead of pretending account-wide coverage

## Common errors
- `snowflake-connector-python` not installed
- account / host mismatch or network egress blocked
- warehouse/database/schema/role do not exist or current principal cannot use them
- authentication failure (password, MFA, OAuth token, key-pair/user public key mismatch)
- discovery permissions insufficient on `<database>.INFORMATION_SCHEMA`
- query rejected by read-only guardrails

## Honest maturity statement
This connector is strong locally and suitable for lab / pilot validation. It should not be called production-ready until validated against a real Snowflake account, real warehouses/databases/schemas, real roles, and real auth material.

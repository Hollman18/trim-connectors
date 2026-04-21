# oracle_database

- Category: databases
- Status: implemented locally / hardened
- Auth: credentials / DSN
- Recommended library: oracledb (`python-oracledb`)
- Runtime: python

## What this connector really is
This connector is a **read-oriented Oracle Database implementation** for this repo. It is locally implemented to a high level, but its remaining uncertainty is exactly where it should be: real Oracle infrastructure, real credentials, real TLS/wallet setup, real permissions, and real schemas.

## Integration path investigated
### Driver choice
I evaluated the realistic Python options:
- **`python-oracledb` / `oracledb`** → official current Oracle Python driver, thin mode by default, optional thick mode, best long-term path
- **`cx_Oracle`** → legacy predecessor; still known in the ecosystem, but not the best choice for new connector work in 2026

Decision:
- use **`oracledb`**
- prefer **thin mode** by default for local completeness and easier installation
- keep **optional thick mode** support for deployments that need Oracle Client behavior or environment-specific compatibility

### Authentication and connectivity considerations
Implemented shape supports:
- `username` + `password`
- `dsn` directly, or `host` + `service_name` / `sid`
- TCP or TCPS
- optional wallet path / wallet password
- optional `config_dir`
- optional `current_schema`

Not claimed as fully validated until real environment testing exists:
- mTLS specifics for a given wallet package
- TNS aliases from real `tnsnames.ora`
- enterprise auth variants outside basic credentials

### Query safety stance
The connector is intentionally conservative:
- only read-only query prefixes allowed in raw mode
- comments and multi-statement batches rejected
- blocking of common Oracle write/DDL/procedural/network/file packages and clauses
- structured SELECT path available so callers do not need to craft raw SQL for common reads

### Discovery stance
Discovery uses `ALL_TAB_COLUMNS` + `ALL_OBJECTS` because that is the most realistic non-SYS, read-user-friendly metadata route. It discovers what the current principal can actually see instead of pretending to have universal coverage.

## Capabilities implemented
- `connect`
- `test`
- `read`
- `discover`
- dry-run validation
- retry integration through repo core retry layer
- error classification into config/auth/transient/permanent buckets
- JSON-safe payloads aligned with repo schema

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

## Production-leaning config example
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
  "connect_timeout": 20,
  "transport_connect_timeout": 20,
  "expire_time": 5,
  "current_schema": "TRIM_READ",
  "discover_limit": 100,
  "discover_schemas": ["TRIM_READ"]
}
```

## Local maturity
**Locally implemented:** yes  
**Remotely validated on real Oracle instance:** not yet  
**Honest maturity label:** implemented locally / hardened

## Remaining real-world work
Only environment-dependent work remains:
- real Oracle listener/service/SID reachability
- real credentials
- real wallet / TCPS assets if required
- real permissions for `dual`, target tables, `ALL_TAB_COLUMNS`, `ALL_OBJECTS`
- validation of actual schemas/tables/queries in the target deployment

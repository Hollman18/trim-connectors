# aveva_historian

- Category: scada
- Runtime: python
- Auth: credentials
- Recommended library/SDK: `pyodbc` + a SQL Server ODBC driver
- Status: implemented locally, pending only real AVEVA Historian environment validation

## Purpose
Connect to **AVEVA Historian** through its most realistic and repo-compatible northbound surface:
**SQL Server / ODBC read access** to the historian runtime database and retrieval objects.

This connector covers:
- connectivity checks
- historian-aware current value reads
- historical time-series reads
- tag discovery from metadata tables/views
- optional raw read-only SQL for deployment-specific cases

## Why this runtime
**Python + pyodbc** is the right choice here because AVEVA Historian is fundamentally a SQL Server-backed historian family and the most practical cross-platform integration surface is its SQL/ODBC retrieval layer.

That beats:
- inventing a fake generic REST interface that many installations do not expose
- coupling to Windows-only proprietary tooling
- pretending OPC UA is the native historian query surface when the real historian semantics usually live in SQL retrieval objects

It gives:
- good local mockability
- deployment realism
- strong read/test/discover fit
- controllable guardrails and retries

## Integration model researched and chosen
For AVEVA Historian, the practical options are roughly:

1. **Windows-only native/vendor tooling path**
   - high friction
   - weak fit for this repo
   - poor local portability

2. **Indirect SCADA/OPC-style exposure**
   - useful for live values in some architectures
   - weaker for native historian-style history queries and metadata

3. **SQL Server / ODBC retrieval surface**
   - strongest fit for this repo
   - realistic for Wonderware/AVEVA Historian deployments
   - easy to model honestly with pyodbc
   - preserves only environment-specific debt at the end

So this connector explicitly targets **AVEVA Historian via SQL Server/ODBC**, commonly against the **Runtime** database and historian retrieval objects such as `Tag`, `Live` and `History` or site-specific equivalents.

## Scope covered
- `connect`: SQL/ODBC config normalization, auth shaping, driver/session setup, dry-run support
- `test`: verifies SQL connectivity and checks for tag/current/history sources
- `read`:
  - `current` mode for latest value per tag
  - `history` mode for time-range reads
  - `sql` mode for read-only deployment-specific SQL
- `discover`: tag metadata preview from the configured tag table/view
- structured retries and error mapping
- overrideable table/view/column names for real deployment differences

## Out of scope
This connector does **not** claim to cover:
- historian writes/backfill
- historian administration
- AVEVA IDE / System Management Console automation
- collector configuration
- alarm/event historian specifics beyond what a site exposes in SQL
- proprietary Windows-only client libraries

## Default historian assumptions
Defaults intentionally align with common AVEVA/Wonderware Historian naming patterns:
- database: `Runtime`
- tag source: `dbo.Tag`
- current source: `dbo.Live`
- history source: `dbo.History`
- tag key: `TagName`
- timestamp key: `DateTime`
- value key: `Value`
- quality key: `QualityDetail`

These are **not hard promises**. Every source and column can be overridden because real deployments differ.

## Configuration
### Minimal
```json
{
  "host": "historian-sql.company.local",
  "database": "Runtime",
  "user": "trim_reader",
  "password": "secret"
}
```

### DSN example
```json
{
  "dsn": "AvevaHistorianProd",
  "user": "trim_reader",
  "password": "secret"
}
```

### Explicit deployment override example
```json
{
  "host": "historian-sql.company.local",
  "database": "Runtime",
  "user": "trim_reader",
  "password": "secret",
  "tag_table": "dbo.Tag",
  "current_source": "dbo.Live",
  "history_source": "dbo.History",
  "tag_name_column": "TagName",
  "current_tag_column": "TagName",
  "current_time_column": "DateTime",
  "current_value_column": "Value",
  "history_tag_column": "TagName",
  "history_time_column": "DateTime",
  "history_value_column": "Value",
  "history_quality_column": "QualityDetail",
  "encrypt": true,
  "trust_server_certificate": false,
  "query_timeout": 60
}
```

## Read examples
### Current value
```json
{
  "operation": "current",
  "tags": ["Plant1.Line2.Tank101.Level"]
}
```

### Historical query
```json
{
  "operation": "history",
  "tags": ["Utilities.Boiler01.SteamFlow"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T01:00:00Z",
  "limit": 500
}
```

### Relative historical window
```json
{
  "operation": "history",
  "tag": "Utilities.Boiler01.SteamFlow",
  "range_hours": 4
}
```

### Raw read-only SQL
```json
{
  "operation": "sql",
  "sql": "SELECT TOP 10 TagName, DateTime, Value FROM dbo.History WHERE TagName = ? ORDER BY DateTime DESC",
  "params": ["Utilities.Boiler01.SteamFlow"]
}
```

## Discover behavior
`discover()` returns:
- implementation notes
- effective source mapping
- live tag preview when connected
- graceful fallback hints when catalog permissions or objects are missing

## Error handling
The connector maps common SQL/ODBC outcomes into shared payloads:
- auth/login failures -> `auth_error`
- timeouts/network issues -> `transient_connection_error`
- invalid config/query shape -> `config_error`
- malformed or disallowed read requests -> `read_error` or `config_error`
- non-transient database failures -> `permanent_connection_error`

## Retry behavior
SQL operations use the shared retry policy. Relevant knobs:
- `max_retries`
- `retry_total_time_budget_seconds`
- `retry_base_delay_seconds`
- `retry_backoff_multiplier`
- `retry_max_delay_seconds`

## Local validation status
Validated locally with unit tests for:
- dry-run connection and previews
- pyodbc-style connection string building
- current value reads
- history reads
- partial failures across multiple tags
- read-only SQL guardrails
- discovery previews
- test payloads

## Remaining real-environment dependency
Only the following remain external:
- real AVEVA Historian SQL Server / Runtime endpoint or DSN
- real credentials and permissions
- actual Tag/Live/History table or view exposure
- real tag names and historian data
- version/site-specific object names or column differences when they differ from defaults

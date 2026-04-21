# aveva_historian

AVEVA Historian connector implemented for the **Historian family only**, through its realistic **SQL Server / ODBC retrieval surface**.

## Scope covered locally
- `connect`: config normalization, SQL Server auth/session setup, dry-run support
- `test`: SQL connectivity plus historian object presence checks
- `read`: current value reads, historical time-series reads and optional raw read-only SQL
- `discover`: tag metadata preview from the configured historian tag table/view
- retries, structured SQL/ODBC error mapping, safe logging, partial results, deployment overrides

## Runtime choice
**Python + pyodbc**

Why:
- AVEVA Historian is commonly queried through SQL Server-backed retrieval objects
- this repo is Python-first
- SQL/ODBC is more realistic here than inventing a generic REST path
- easy local testing with mocked driver behavior

## Integration path chosen
This connector targets **AVEVA Historian / Wonderware Historian** through the SQL Server layer usually associated with the **Runtime** database and historian retrieval objects.

Common defaults used:
- `dbo.Tag`
- `dbo.Live`
- `dbo.History`
- `TagName`
- `DateTime`
- `Value`
- `QualityDetail`

All of those remain overrideable because real installations differ.

## Explicitly out of scope
- historian writes/backfill
- administration and collector management
- Windows-only native tooling automation
- proprietary APIs not locally testable in this repo

## Minimal config
```json
{
  "host": "historian-sql.company.local",
  "database": "Runtime",
  "user": "trim_reader",
  "password": "secret"
}
```

## Real-environment dependency left on purpose
Only these should remain pending after local implementation:
- reachable real AVEVA Historian SQL endpoint or DSN
- real credentials
- real permissions on Runtime/tag/history objects
- real tag names and historian content
- site/version-specific object names if they differ from defaults

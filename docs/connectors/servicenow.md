# servicenow

- Category: cmms
- Runtime: python
- Auth: oauth2 + basic supported at runtime
- Recommended library/SDK: requests
- License status: approved

## Purpose
Read-only ServiceNow connector focused on the REST Table API and metadata discovery using `sys_db_object` and `sys_dictionary`.

## Runtime decision
**Python + requests** is the most practical choice for this repo because:
- ServiceNow integration here is HTTP-first, not SDK-first
- it aligns with the repo's hardened HTTP connector patterns
- it is easy to unit-test locally without a live tenant
- it keeps auth, retries, logging and response normalization fully under repo control

## Integration decision
Chosen approach:
- **primary data path:** `GET /api/now/table/{table}` and `GET /api/now/table/{table}/{sys_id}`
- **metadata discovery:** read `sys_db_object` and `sys_dictionary` through the same Table API
- **auth:** support `basic`, bearer token, and OAuth token exchange against `oauth_token.do`

This is more realistic for the repo than inventing a custom SDK dependency or pretending tenant-specific schemas can be known locally.

## What is implemented locally
- `connect`
- `test`
- `read`
  - table collection reads
  - single record reads by `sys_id`
  - dictionary/field describe
  - table listing
  - reusable `profiles` with per-call overrides
  - runtime-facing metadata such as `request_url`, `record_count`, `pages_fetched`, `table`, `scope`
- `discover`
  - preview of tables
  - optional per-table field previews
  - profile listing
- retries / transient error mapping
- rate-limit mapping
- logging with header/secret redaction
- dry-run support
- config normalization and validation
- unit tests with mocked HTTP responses

## Real-world dependencies that remain
Only environment-specific validation remains:
- reachable real ServiceNow instance
- valid credentials / OAuth client / tokens
- actual ACLs / roles / scopes
- real tenant tables and fields

## Maturity statement
Current status should be treated as **implemented-v2-hardened locally**.
It is locally serious and test-covered, but **not lab-tested nor field-tested** until exercised against a real ServiceNow tenant.

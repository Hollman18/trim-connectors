# canary_historian

- Category: scada
- Runtime: python
- Auth: token
- Recommended library/SDK: `requests`
- Status: implemented locally, pending only real Canary environment validation

## Purpose
Connect to **Canary Historian** through the realistic **Canary Views Web Read API v2** surface for:
- connectivity checks
- browse/discovery previews
- current value reads
- historical/raw reads
- processed/aggregate historian reads
- controlled raw request passthrough for deployment-specific API usage

## Why this runtime
**Python + requests** is the best fit for this repo because the strongest publicly documented northbound surface is Canary's HTTP/JSON Read API, not a machine-local proprietary SDK workflow.

It gives:
- low dependency footprint
- easy unit-test mocking
- strong retry/error handling
- flexible auth handling for apiToken/userToken workflows

## What was researched and why this path was chosen
Publicly reachable Canary materials point to a practical integration path:
- Canary product pages state the Historian supports **REST API, ODBC, and Web API data access**
- Canary community knowledge-base articles reference the **web Read API** and Postman examples
- Canary publishes documentation at `readapi.canarylabs.com`
- That documentation exposes endpoints such as:
  - `/getTimeZones`
  - `/getUserToken`
  - `/browseNodes`
  - `/browseTags`
  - `/browseStatus`
  - `/getTagData2`
  - `/getTagProperties`
  - `/getTagContext`

Given that evidence, the most reasonable repo-aligned integration is the **Views Read API**, typically rooted at something like:

`https://<host>:55236/api/v2`

## Covered scope
This connector covers:
- Canary Views Read API v2
- read-only historian access over HTTP/JSON
- browse-assisted tag selection
- current and historical reads
- aggregate/processed reads through `aggregateName` + `aggregateInterval`

## Out of scope
This connector does **not** claim to cover:
- Canary write/store-and-forward APIs
- live streaming subscriptions
- Canary admin/configuration changes
- historian writes/backfills/deletes
- guarantees about actual server-side views, datasets, permissions, or tag availability

## Supported auth modes
- `api_token`
- `bearer`
- `user_token`
- `username_password` -> mints `userToken` via `/getUserToken`
- `none`

## Configuration
### Minimal
```json
{
  "host": "canary.company.local",
  "use_tls": true,
  "auth_mode": "api_token",
  "api_token": "XXXX-XXXX-XXXX-XXXX"
}
```

### Explicit / hardened
```json
{
  "base_url": "https://canary.company.local:55236",
  "api_path": "/api/v2",
  "auth_mode": "username_password",
  "username": "DOMAIN\\svc_trim",
  "password": "secret",
  "application": "trim-connectors",
  "timezone": "UTC",
  "verify_tls": true,
  "preflight_on_connect": true,
  "discover_path": "{Diagnostics}",
  "discover_query": "Sys.Memory",
  "discover_deep": false,
  "discover_max_size": 100,
  "read_max_size": 1000,
  "token_transport": "body"
}
```

## Read examples
### Current value
```json
{
  "operation": "current",
  "tags": ["{Diagnostics}.Sys.Memory Physical"]
}
```

### Raw historical query
```json
{
  "operation": "history",
  "tags": ["{Diagnostics}.Sys.Memory Physical"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T01:00:00Z",
  "include_quality": true,
  "max_size": 500
}
```

### Relative history window
```json
{
  "operation": "history",
  "tag": "{Diagnostics}.Sys.Memory Physical",
  "range_hours": 4
}
```

### Aggregate / processed query
```json
{
  "operation": "history",
  "tags": ["{Diagnostics}.Sys.Memory Physical"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T12:00:00Z",
  "aggregate_name": "TimeAverage2",
  "aggregate_interval": "1:00:00"
}
```

### Browse-assisted read
```json
{
  "operation": "current",
  "path": "{Diagnostics}",
  "search": "Sys.Memory",
  "max_size": 10
}
```

## Discover behavior
`discover()` always returns:
- implementation notes
- effective configuration snapshot

When live connectivity is available it also returns:
- browse status preview
- browse node preview
- browse tag preview
- continuation token if Canary indicates more results are available

## Error handling
The connector maps both HTTP outcomes and Canary API `statusCode` values into the shared schema:
- HTTP `401/403` or API `Unauthorized` -> `auth_error`
- HTTP `404` -> `permanent_connection_error`
- HTTP `429` or API too-many-requests style status -> `rate_limit`
- HTTP `408/425/502/503/504` -> `transient_connection_error`
- API bad request / invalid continuation -> `read_error`
- invalid config/missing inputs -> `config_error`
- malformed responses -> `read_error`

## Retry behavior
HTTP calls use the shared retry policy. Configurable knobs:
- `max_retries`
- `retry_total_time_budget_seconds`
- `retry_base_delay_seconds`
- `retry_backoff_multiplier`
- `retry_max_delay_seconds`

## Runtime-facing notes
Read responses now carry more traceability-oriented metadata, including resolved tags, browse-assisted tag resolution context, time-range hints and the effective tag-data endpoint used.

## Local validation status
Validated locally with unit tests for:
- dry-run connect/test/read
- username/password -> userToken connect flow
- current sample normalization
- history/aggregate normalization
- browse-assisted reads
- partial results when API errors coexist with data
- auth error mapping from API `statusCode`
- live-style test and discover previews

## Remaining real-environment dependency
Only the following remain external:
- real Canary Views Read API deployment
- real credentials / apiToken / userToken / permissions
- real views, browse roots, datasets and tags
- actual TLS/certificate posture of the target server
- exact live-server/version behavior confirmation against a real Canary installation

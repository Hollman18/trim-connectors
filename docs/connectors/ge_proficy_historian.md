# ge_proficy_historian

- Category: scada
- Runtime: python
- Auth: credentials
- Recommended library/SDK: `requests`
- Status: implemented locally, pending only real Proficy Historian environment validation

## Purpose
Connect to **GE Digital Proficy Historian** through a realistic **northbound REST/Web API layer** for:
- connectivity checks
- tag discovery previews
- current value reads
- historical time-series reads
- controlled raw request passthrough for deployment-specific endpoints

## Why this runtime
**Python + requests** is the right default here because the realistic, supportable, cross-platform option for this repo is HTTP/JSON integration rather than tight coupling to Windows-only native SDKs.

It gives:
- low dependency footprint
- easy unit-test mocking
- strong retry/error handling
- flexible adaptation to version/gateway path differences

## Integration model researched and chosen
For the broad "GE Proficy" space, the practical choices are not all equally good for this repo:

1. **Native SDK / Windows APIs**
   - usually higher friction
   - more environment-coupled
   - weaker fit for Linux/Python local validation

2. **OPC UA exposure**
   - useful for some plant integrations
   - less natural for historian-centric historical query semantics unless a dedicated HA layer is exposed

3. **REST/Web API gateway to Historian**
   - best fit for this repository
   - supports read/test/discover cleanly
   - cross-platform and mockable
   - keeps the only final dependency in the real deployed Historian/gateway itself

So this connector explicitly covers **Proficy Historian via REST/Web API/gateway**, not the entire Proficy product family.

## Covered family
This connector covers:
- **GE Digital Proficy Historian**
- read-oriented historian access over HTTP/JSON
- deployments where endpoints can be expressed as configurable templates

## Out of scope
This connector does **not** claim to cover:
- Proficy MES APIs and workflows
- CIMPLICITY runtime object model
- direct OLE DB/COM/Excel add-in automation
- historian writes/backfills/administration
- collector management

## Supported auth modes
- `basic`
- `bearer`
- `api_key`
- `none`

## Configuration
### Minimal
```json
{
  "host": "historian.company.local",
  "use_tls": true,
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret"
}
```

### Explicit endpoint templates
```json
{
  "base_url": "https://historian.company.local",
  "api_path": "/historian-rest-api/v1",
  "health_path": "/info",
  "tags_path": "/tags",
  "current_value_path_template": "/tags/{tag_name}/current",
  "history_path_template": "/tags/{tag_name}/history",
  "discover_query_param": "q",
  "discover_limit_param": "limit",
  "history_start_param": "startTime",
  "history_end_param": "endTime",
  "history_max_count_param": "maxCount",
  "auth_mode": "bearer",
  "access_token": "env:PROFICY_TOKEN",
  "verify_tls": true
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
  "max_count": 500
}
```

### Relative history window
```json
{
  "operation": "history",
  "tag": "Utilities.Boiler01.SteamFlow",
  "range_hours": 4
}
```

## Discover behavior
`discover()` always returns:
- implementation notes
- effective configuration snapshot

When live connectivity is available it also returns:
- a normalized tag preview from the configured discovery endpoint
- lightweight traceability metadata such as the discovery URL and query used

## Error handling
The connector maps common HTTP outcomes into the shared schema:
- `401/403` -> `auth_error`
- `404` -> `permanent_connection_error`
- `429` -> `rate_limit`
- `408/425/502/503/504` -> `transient_connection_error`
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
The connector now emits structured request logs, preserves request/range/template metadata in read results, and normalizes discovery previews toward `tag_name`-friendly records for easier downstream mapping.

## Local validation status
Validated locally with unit tests for:
- dry-run connect/test/read/discover
- live-style preflight with mocked HTTP session
- current value normalization
- history normalization
- partial failures
- auth error mapping
- discovery previews

## Remaining real-environment dependency
Only the following remain external:
- real Proficy Historian REST/Web API/gateway availability
- real credentials and permissions
- real tag names/time-series data
- customer/version-specific path conventions when they differ from defaults
- real licensing/version confirmation

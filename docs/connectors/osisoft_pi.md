# osisoft_pi

- Category: scada
- Runtime: python
- Auth: credentials
- Recommended library/SDK: `requests` with optional `requests-kerberos` / `requests-ntlm`
- Status: implemented locally, pending only real PI environment validation

## Purpose
Connect to **OSIsoft / AVEVA PI System** through **PI Web API** for:
- connectivity checks
- current value reads
- recorded/historical time-series reads
- discovery of PI Data Servers and AF Servers
- optional search-driven discovery

## Why this runtime
**Python + requests** is the right default here because PI Web API is an HTTP/JSON integration surface. It gives:
- minimal dependency footprint
- strong testability via request mocking
- straightforward retry/error handling
- optional support for Kerberos/NTLM without forcing those dependencies for dry-run/local validation

## Integration model researched
This connector is built around the realistic northbound PI pattern:

1. **PI Web API base**
   - usually hosted in IIS
   - commonly exposed under `/piwebapi`

2. **Connectivity / preflight**
   - `GET /piwebapi/system`

3. **Discovery**
   - `GET /piwebapi/dataservers`
   - `GET /piwebapi/assetservers`
   - `GET /piwebapi/search/query?q=...`

4. **Target resolution**
   - PI Point path -> `GET /piwebapi/points?path=...`
   - AF Attribute path -> `GET /piwebapi/attributes?path=...`

5. **Reads**
   - current single -> `GET /piwebapi/streams/{webId}/value`
   - current multi -> `GET /piwebapi/streamsets/value?webId=...`
   - history single -> `GET /piwebapi/streams/{webId}/recorded`
   - history multi -> `GET /piwebapi/streamsets/recorded?webId=...`

## Supported auth modes
- `basic`
- `bearer`
- `none`
- `cookie`
- `kerberos` *(requires optional `requests-kerberos` package)*
- `ntlm` *(requires optional `requests-ntlm` package)*

## Configuration
### Minimal
```json
{
  "host": "piwebapi.company.local",
  "use_tls": true,
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret"
}
```

### Explicit base URL
```json
{
  "base_url": "https://piwebapi.company.local",
  "web_api_path": "/piwebapi",
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret",
  "verify_tls": true
}
```

### Kerberos/Negotiate example
```json
{
  "base_url": "https://piwebapi.company.local",
  "auth_mode": "kerberos"
}
```

### NTLM example
```json
{
  "base_url": "https://piwebapi.company.local",
  "auth_mode": "ntlm",
  "username": "DOMAIN\\svc_trim",
  "password": "secret"
}
```

## Read examples
### Current value from PI Point path
```json
{
  "operation": "current",
  "paths": ["\\\\PISRV01\\sinusoid"]
}
```

### Current value from AF Attribute path
```json
{
  "operation": "current",
  "paths": ["\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"]
}
```

### Current values from multiple WebIds
```json
{
  "operation": "current",
  "web_ids": [
    "P0AbCdEfGhIjKlMnOpQrStUvWxYz1",
    "P0AbCdEfGhIjKlMnOpQrStUvWxYz2"
  ]
}
```

### Historical/recorded data
```json
{
  "operation": "history",
  "paths": ["\\\\PISRV01\\sinusoid"],
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T06:00:00Z",
  "max_count": 1000
}
```

### Relative history window
```json
{
  "operation": "history",
  "paths": ["\\\\PISRV01\\sinusoid"],
  "range_hours": 6
}
```

## Discover behavior
`discover()` always returns implementation notes, capability/scope metadata, and effective configuration. When live connectivity is available it also returns:
- `dataservers`
- `assetservers`
- optional `search` results if `discover_query` is configured

## Runtime-facing output details
`read()` records now include target trace fields such as:
- `target`
- `requested_target`
- `resource_type`
- `resolution_method`

`read()` metadata also includes target summaries, resolved-target previews, and history-window metadata for recorded reads.
`test()` includes endpoint check metadata for `/system`, `/dataservers`, and `/assetservers`.
The connector treats omitted targets in multi-target streamset responses as partial failures instead of silently succeeding.

## Error handling
The connector maps PI Web API conditions into the shared connector schema:
- `401/403` -> `auth_error`
- `404` -> `permanent_connection_error`
- `429` -> `rate_limit`
- `408/425/502/503/504` -> `transient_connection_error`
- invalid config / missing inputs -> `config_error`
- malformed PI responses -> `read_error`

## Retry behavior
HTTP calls use the shared retry policy for transient conditions. Configurable knobs:
- `max_retries`
- `retry_total_time_budget_seconds`
- `retry_base_delay_seconds`
- `retry_backoff_multiplier`
- `retry_max_delay_seconds`

## Local validation status
Validated locally through unit tests for:
- dry-run connect/test/read/discover
- PI Point path resolution
- current reads
- historical reads
- partial failures
- auth error mapping
- discovery against mocked PI Web API responses

## Remaining real-environment dependency
Only the following remain external to local completion:
- real PI Web API server availability
- real credentials / SSO context
- real Data Archive / AF objects and WebIds
- real IIS/TLS/proxy/security posture

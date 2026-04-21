# canary_historian

Canary Historian connector implemented for the **Canary Views Web Read API v2** surface.

## Scope covered locally
- `connect`: config normalization, auth/session setup, optional token acquisition via `/getUserToken`, optional preflight against `/getTimeZones`
- `test`: validates the Read API plus browse status and a lightweight browse preview
- `read`: current value reads, raw historical reads, processed/aggregate reads, and controlled request passthrough
- `discover`: implementation notes, effective config, live node/tag preview when available
- retries, structured HTTP/API-status error mapping, continuation handling, safe auth sanitization, dry-run support
- browse-assisted tag resolution using `path`/`search` when explicit tags are not supplied

## Runtime choice
**Python + requests**

Why:
- this repo is Python-first
- Canary exposes a realistic northbound HTTP/JSON surface via the Views Read API
- easy local testability with mocked sessions
- low dependency footprint and clear retry/error handling

## Integration path chosen
This implementation targets **Canary Historian through the Canary Views Web Read API**.

Evidence publicly available from Canary:
- Canary publishes a Read API documentation site at `readapi.canarylabs.com`
- Canary community articles reference the **web Read API** and Postman examples
- Canary product pages explicitly mention **REST API, ODBC, and Web API data access**

For this repo, the Views Read API is the strongest fit because it is:
- cross-platform
- HTTP/JSON native
- directly aligned to historian reads and browse workflows
- locally mockable without Windows-only SDK coupling

## Explicitly out of scope
- historian writes / store-and-forward write API
- live subscription streaming (`getLiveData*`)
- asset/event APIs beyond light discover notes
- admin/configuration changes inside Canary
- any claim about a real server, dataset, token, or permission set

## Default endpoint assumptions
- Base URL: `https://<host>:55236/api/v2`
- Preflight: `POST /getTimeZones`
- Browse nodes: `POST /browseNodes`
- Browse tags: `POST /browseTags`
- Browse status: `POST /browseStatus`
- Read values: `POST /getTagData2`
- Optional token minting: `POST /getUserToken`

## Minimal config
```json
{
  "host": "canary.company.local",
  "use_tls": true,
  "auth_mode": "api_token",
  "api_token": "XXXX-XXXX-XXXX-XXXX"
}
```

## Alternate auth with username/password
```json
{
  "host": "canary.company.local",
  "use_tls": true,
  "auth_mode": "username_password",
  "username": "DOMAIN\\svc_trim",
  "password": "secret",
  "application": "trim-connectors"
}
```

## Read examples
### Current value
```python
connector.read({
  "operation": "current",
  "tags": ["{Diagnostics}.Sys.Memory Physical"]
})
```

### Raw historical values
```python
connector.read({
  "operation": "history",
  "tags": ["{Diagnostics}.Sys.Memory Physical"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T01:00:00Z",
  "max_size": 500,
  "include_quality": true
})
```

### Processed / aggregate values
```python
connector.read({
  "operation": "history",
  "tags": ["{Diagnostics}.Sys.Memory Physical"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T12:00:00Z",
  "aggregate_name": "TimeAverage2",
  "aggregate_interval": "1:00:00"
})
```

### Browse-assisted query
```python
connector.read({
  "operation": "current",
  "path": "{Diagnostics}",
  "search": "Sys.Memory",
  "max_size": 10
})
```

### Raw passthrough request
```python
connector.read({
  "operation": "request",
  "path": "/api/v2/getTagProperties",
  "json": {"tags": ["{Diagnostics}.Sys.Memory Physical"]}
})
```

## Real-environment dependency left on purpose
Only these should remain pending after local implementation:
- reachable real Canary Views Read API endpoint
- real credentials, API token, or user token
- real views/datasets/tag names and permissions
- environment-specific TLS/certificate posture
- confirmation of the exact server/version behavior against a live Canary deployment

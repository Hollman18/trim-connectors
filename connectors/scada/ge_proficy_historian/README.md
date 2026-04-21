# ge_proficy_historian

Proficy Historian connector implemented for the **Historian family only**, through a configurable **REST/Web API** layer.

## Scope covered locally
- `connect`: config normalization, auth/session setup, optional preflight against a configurable health/info endpoint
- `test`: validates health/info endpoint plus a tag discovery preview endpoint
- `read`: current value reads and historical reads for one or many tags
- `discover`: implementation notes, effective config, live tag preview when available
- retries, structured HTTP error mapping, safe auth/header sanitization, dry-run support
- flexible path/query templates for deployment-specific Historian REST gateways

## Runtime choice
**Python + requests**

Why:
- this repo is Python-first
- the realistic northbound integration surface for cross-platform access is HTTP/JSON, not Windows-only native APIs
- easy local testability with mocked sessions
- low dependency footprint and clear error handling

## Integration path chosen
This implementation targets **GE Digital Proficy Historian** behind a REST-capable northbound layer.

That layer may be:
- a native Historian REST/Web API exposure
- an official or customer gateway in front of Historian
- a reverse proxy/middleware that publishes Historian queries over HTTP/JSON

The connector assumes configurable endpoints such as:
- health/info
- tag discovery/listing
- current value by tag
- historical value query by tag

This is the most defensible path for this repo because it is:
- cross-platform
- testable locally without Windows SDK coupling
- compatible with the repo's existing HTTP-oriented connectors
- realistic for historian-style read use cases

## Explicitly out of scope
- Proficy MES process/workflow APIs
- CIMPLICITY HMI/SCADA object model
- Windows COM/OLE DB/Excel automation
- collector configuration/administration
- historian writes/backfills

## Minimal config
```json
{
  "host": "historian.company.local",
  "use_tls": true,
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret"
}
```

## More explicit config
```json
{
  "base_url": "https://historian.company.local",
  "api_path": "/historian-rest-api/v1",
  "health_path": "/info",
  "tags_path": "/tags",
  "current_value_path_template": "/tags/{tag_name}/current",
  "history_path_template": "/tags/{tag_name}/history",
  "auth_mode": "bearer",
  "access_token": "env:PROFICY_TOKEN",
  "verify_tls": true,
  "discover_query_param": "q",
  "discover_limit_param": "limit"
}
```

## Auth modes
- `basic`
- `bearer`
- `api_key`
- `none`

## Read examples
### Current value
```python
connector.read({
  "operation": "current",
  "tags": ["Plant1.Line2.Tank101.Level"]
})
```

### Historical values
```python
connector.read({
  "operation": "history",
  "tags": ["Utilities.Boiler01.SteamFlow"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T01:00:00Z",
  "max_count": 500
})
```

### Relative historical window
```python
connector.read({
  "operation": "history",
  "tag": "Utilities.Boiler01.SteamFlow",
  "range_hours": 4
})
```

### Raw passthrough request
```python
connector.read({
  "operation": "request",
  "method": "GET",
  "path": "/historian-rest-api/v1/tags?limit=10"
})
```

## Real-environment dependency left on purpose
Only these should remain pending after local implementation:
- reachable real Proficy Historian REST/Web API deployment or gateway
- real credentials/tokens/API keys
- real tag names and historian content
- customer-specific endpoint paths/query names if they differ from defaults
- real licensing/version validation

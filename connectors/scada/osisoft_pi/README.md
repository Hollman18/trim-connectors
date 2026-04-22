# osisoft_pi

PI System connector implemented against **PI Web API**.

## Scope covered locally
- `connect`: config normalization, auth/session setup, optional preflight against `/piwebapi/system`
- `test`: validates `/system`, `/dataservers`, `/assetservers`
- `read`: current values and recorded history/time series
- `discover`: server inventory plus optional PI Web API search results
- path resolution: PI Point paths and AF Attribute paths to `WebId`
- retries, error mapping, safe logging, dry-run support
- per-record target trace metadata (`target`, `requested_target`, `resource_type`, `resolution_method`)
- explicit partial detection when a PI streamset omits one of the requested targets

## Runtime choice
**Python + requests**

Why:
- PI Web API is HTTP/JSON-first, so `requests` is the most pragmatic baseline
- no mandatory heavy SDK required for local implementation/testing
- easy to mock in unit tests
- optional integrated-auth extensions can be added via `requests-kerberos` / `requests-ntlm`

## Realistic integration path
This connector assumes northbound access to **PI Web API** (usually IIS-hosted under `/piwebapi`).

Typical endpoints used:
- `GET /piwebapi/system`
- `GET /piwebapi/dataservers`
- `GET /piwebapi/assetservers`
- `GET /piwebapi/points?path=...`
- `GET /piwebapi/attributes?path=...`
- `GET /piwebapi/streams/{webId}/value`
- `GET /piwebapi/streams/{webId}/recorded`
- `GET /piwebapi/streamsets/value?webId=...`
- `GET /piwebapi/streamsets/recorded?webId=...`
- `GET /piwebapi/search/query?q=...`

## Auth modes
Supported by config/runtime:
- `basic`
- `bearer`
- `none`
- `cookie`
- `kerberos` *(optional package required)*
- `ntlm` *(optional package required)*

## Minimal config
```json
{
  "host": "piwebapi.company.local",
  "use_tls": true,
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret"
}
```

## Current value read examples
By PI Point path:
```python
connector.read({
  "operation": "current",
  "paths": ["\\\\PISRV01\\sinusoid"]
})
```

By AF Attribute path:
```python
connector.read({
  "operation": "current",
  "paths": ["\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"]
})
```

By WebId:
```python
connector.read({
  "operation": "current",
  "web_ids": ["P0AbCdEfGhIjKlMnOpQrStUvWxYz"]
})
```

## Historical/recorded read example
```python
connector.read({
  "operation": "history",
  "paths": ["\\\\PISRV01\\sinusoid"],
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T01:00:00Z",
  "max_count": 1000
})
```

Relative ranges are also supported:
```python
connector.read({
  "operation": "history",
  "paths": ["\\\\PISRV01\\sinusoid"],
  "range_hours": 4
})
```

## Discovery
`discover()` returns:
- implementation notes
- capability/scope summary
- effective configured endpoints
- PI Data Servers from `/dataservers`
- AF Servers from `/assetservers`
- optional search results if `discover_query` is configured

`read()` and `test()` now also emit more runtime-facing metadata:
- target summaries and resolved-target previews
- history window metadata for recorded reads
- endpoint check metadata for `/system`, `/dataservers`, `/assetservers`
- scope metadata so downstream mapping can distinguish PI Web API scope explicitly

## Known real-environment dependencies
The connector is locally implemented, but live validation still depends on:
- reachable PI Web API
- real PI auth setup/credentials
- actual PI Data Archive / AF content
- organization-specific TLS / IIS / SSO configuration

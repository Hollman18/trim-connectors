# rockwell_factorytalk

FactoryTalk connector implemented with **explicit scope: FactoryTalk Historian SE exposed through a PI Web API-compatible HTTP layer**.

## What this connector actually covers
Rockwell's *FactoryTalk* name spans several products and families. A generic "FactoryTalk API" is not a single stable integration surface.

For this repo, the most realistic and locally-completable path is:
- **FactoryTalk Historian SE**
- northbound access via **PI Web API-compatible endpoints**
- HTTP/JSON reads for current values, recorded history, and discovery

This is the part of the FactoryTalk ecosystem that can be implemented robustly in Python and validated locally without depending on Windows-only vendor SDKs.

## Why this path was chosen
Investigated options:
1. **FactoryTalk View / native .NET vendor SDKs**  
   Too environment-specific, Windows-tied, licensing-sensitive, and not realistically testable locally in this repo.
2. **FactoryTalk Linx / OPC UA gateway path**  
   Realistic for plant data access, but that is better represented as OPC UA transport or a View/Linx-specific connector, not a generic FactoryTalk umbrella.
3. **FactoryTalk Historian SE / PI Web API-compatible access**  
   Best fit for this repo: stable HTTP interface, mockable, already aligned with existing PI-oriented connector patterns, and supports connect/test/read/discover cleanly.

Verdict: this connector is intentionally scoped to **FactoryTalk Historian / PI Web API compatibility**.

## Runtime choice
**Python + requests**

Why:
- the covered integration surface is HTTP/JSON
- excellent local testability with mocks
- easy reuse of the hardened PI Web API logic already present in the repo
- optional integrated-auth support remains possible through `requests-kerberos` / `requests-ntlm`

## Covered locally
- `connect`: config normalization, alias handling, auth/session setup, optional preflight against `/piwebapi/system`
- `test`: validates `/system`, `/dataservers`, `/assetservers`
- `read`: current values and recorded history/time series
- `discover`: server inventory plus optional search results
- path resolution: historian point paths and AF Attribute paths to `WebId`
- retries, structured error mapping, safe logging, dry-run support
- per-record target trace metadata inherited from the PI Web API runtime base
- explicit FactoryTalk scope metadata in `test()` and `discover()`

## Explicitly out of scope
- FactoryTalk View SE/ME native runtime APIs
- FactoryTalk Linx direct browse/read without a PI Web API-compatible historian layer
- native OPC DA/DCOM
- FactoryTalk AssetCentre / Batch / Metrics proprietary admin APIs
- writes/commands back into OT systems
- license-bound vendor-only SDK behavior not reproducible locally

## Minimal config
```json
{
  "host": "factorytalk-historian.company.local",
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret"
}
```

## Alias-friendly config
This connector accepts FactoryTalk-oriented aliases and normalizes them internally:

```json
{
  "historian_base_url": "https://factorytalk-historian.company.local",
  "factorytalk_family": "historian_se",
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "env:FACTORYTALK_PASSWORD",
  "discover_query": "Pump",
  "dry_run": false
}
```

Accepted aliases include:
- `historian_base_url`, `pi_web_api_base_url`, `factorytalk_base_url` -> `base_url`
- `historian_host`, `pi_web_api_host`, `factorytalk_host` -> `host`
- `historian_web_api_path`, `piwebapi_path`, `factorytalk_web_api_path` -> `web_api_path`

## Current value read examples
By historian point path:
```python
connector.read({
  "operation": "current",
  "paths": ["\\\\FTHIST01\\sinusoid"]
})
```

By AF attribute path:
```python
connector.read({
  "operation": "current",
  "paths": ["\\\\FTAF01\\PlantDB\\Area A\\Mixer 01|Speed"]
})
```

By WebId:
```python
connector.read({
  "operation": "current",
  "web_ids": ["P0AbCdEfGhIjKlMnOpQrStUvWxYz"]
})
```

## Historical read example
```python
connector.read({
  "operation": "history",
  "paths": ["\\\\FTHIST01\\sinusoid"],
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T01:00:00Z",
  "max_count": 1000
})
```

Or relative range:
```python
connector.read({
  "operation": "history",
  "paths": ["\\\\FTHIST01\\sinusoid"],
  "range_hours": 4
})
```

## Discovery
`discover()` returns:
- coverage notes and scope statement
- effective configured endpoints
- historian/data server inventory from `/dataservers`
- asset server inventory from `/assetservers`
- optional search results if `discover_query` is configured

## Remaining real-environment dependencies
Local implementation is complete, but live validation still depends on:
- reachable FactoryTalk Historian / PI Web API-compatible endpoint
- real credentials / SSO / NTLM / Kerberos environment
- actual historian points, AF attributes, and server topology
- organization-specific Rockwell/PI versioning and licensing

## Maturity statement
This connector is **locally hardened and functionally complete for the covered scope**.
The only intended remaining gap is validation against a real FactoryTalk Historian deployment.

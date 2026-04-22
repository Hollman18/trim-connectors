# osi_pi_af

AF-first connector for **OSIsoft / AVEVA PI Asset Framework** implemented over **PI Web API**.

## What this connector actually covers
This connector is intentionally narrower than `osisoft_pi`.
It focuses on the realistic AF integration flow that is locally implementable and testable in this repo:

- AF server discovery
- AF database discovery
- AF element browse/resolve
- AF attribute browse/resolve
- current value reads for AF attributes
- recorded/history reads for AF attributes
- optional AF-oriented PI Web API search/query

## Why this path was chosen
For PI AF there are multiple possible integration routes, but not all are equally realistic here:

1. **PI AF SDK / native .NET client**  
   Rejected for this repo because it is Windows/runtime/vendor-environment heavy and not realistically locally validated end-to-end here.
2. **Generic PI point-centric connector only**  
   Already covered by `osisoft_pi`, but it is broader and does not make AF scope explicit enough.
3. **PI Web API AF endpoints**  
   Chosen. It is the most realistic northbound integration surface for AF in this repository:
   - `/assetservers`
   - `/assetdatabases`
   - `/elements`
   - `/attributes`
   - `/search/query`
   - `/streams/*` and `/streamsets/*` for attribute-backed values

## Runtime choice
**Python + requests**

Why:
- PI Web API is HTTP/JSON-first
- existing hardened `osisoft_pi` logic can be reused safely
- mock-based testing is straightforward
- optional Kerberos/NTLM auth remains possible via `requests-kerberos` / `requests-ntlm`

## Covered locally
- `connect`: auth/session setup, endpoint normalization, optional `/system` preflight
- `test`: `/system`, `/dataservers`, `/assetservers`, plus optional AF server/database/element resolution checks
- `read`: current values and recorded history for AF attributes
- `discover`: notes, config, AF server inventory, AF database inventory, element inventory, attribute inventory, optional search results
- AF attribute path -> `WebId` resolution
- retries, transient/permanent error mapping, safe logging, dry-run support
- AF-scope metadata in `test()`/`discover()` so downstream runtime can trace AF server/database/element assumptions
- per-record target trace metadata inherited from the PI Web API base implementation

## Not covered here
- PI AF SDK / Windows-native AF client APIs
- PI Builder / Excel integrations
- writes back into AF / PI
- AF Event Frames as a dedicated connector contract
- Analytics authoring, templates management, admin lifecycle operations
- broad PI point-centric scope as the primary contract (use `osisoft_pi` for that)

## Minimal config
```json
{
  "host": "piwebapi.company.local",
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "secret"
}
```

## AF-scoped config
```json
{
  "base_url": "https://piwebapi.company.local",
  "auth_mode": "basic",
  "username": "svc_trim",
  "password": "env:PI_PASSWORD",
  "af_server": "AFSRV01",
  "af_database": "PlantDB",
  "discover_element_path": "\\AFSRV01\\PlantDB\\Area A\\Pump 01",
  "discover_query": "Pump",
  "dry_run": false
}
```

Accepted aliases include:
- `pi_web_api_base_url`, `asset_framework_base_url`, `af_base_url` -> `base_url`
- `pi_web_api_host`, `asset_framework_host`, `af_host` -> `host`
- `piwebapi_path`, `asset_framework_web_api_path`, `af_web_api_path` -> `web_api_path`
- `af_server_name`, `asset_server`, `asset_server_name` -> `af_server`
- `database`, `asset_database`, `af_database_name` -> `af_database`
- `element`, `element_path`, `af_element` -> `default_element_path`

## Current value read examples
By AF attribute path:
```python
connector.read({
  "operation": "current",
  "paths": ["\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"]
})
```

By attribute WebId:
```python
connector.read({
  "operation": "current",
  "web_ids": ["A0AbCdEfGhIjKlMnOpQr"]
})
```

## Historical read example
```python
connector.read({
  "operation": "history",
  "paths": ["\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"],
  "start_time": "2026-04-20T00:00:00Z",
  "end_time": "2026-04-20T01:00:00Z",
  "max_count": 1000
})
```

Or relative range:
```python
connector.read({
  "operation": "history",
  "paths": ["\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"],
  "range_hours": 4
})
```

## Discovery behavior
`discover()` returns:
- AF scope notes
- effective configured endpoints
- asset servers
- asset databases when `af_server` is configured
- elements when `af_server` + `af_database` are configured
- attributes when `discover_element_path` or `default_element_path` is configured
- optional `/search/query` results when `discover_query` is configured

## Real-world dependencies still required
Local implementation is complete for the intended scope, but live validation still depends on:
- reachable PI Web API deployment
- real AF server / database / element / attribute topology
- valid credentials or integrated-auth environment
- permissions to browse AF and read attribute-backed values

## Maturity statement
This connector is **locally hardened and AF-scope complete**.
The only intended remaining gap is validation against a real PI Web API + AF environment.

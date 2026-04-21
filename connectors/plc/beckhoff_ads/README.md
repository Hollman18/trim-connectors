# beckhoff_ads

## Scope
`beckhoff_ads` is the Trim connector for **Beckhoff TwinCAT ADS** exposed through the Python `pyads` runtime.

It covers:
- ADS/TwinCAT session setup with `pyads.Connection`
- optional route setup helpers via `pyads.add_route()` / `pyads.add_route_to_plc()`
- symbol reads by name (`read_by_name`)
- raw ADS reads by `index_group` + `index_offset` when `plc_datatype` is known
- state/device-info inspection when the client exposes those methods
- symbol discovery through `get_all_symbols()`
- optional offline symbol catalogs from CSV/JSON for alias resolution and dry-run previews

It does **not** claim to cover:
- Beckhoff writes/commands
- TwinCAT notifications/subscriptions
- route creation that can be validated without a real Beckhoff target
- arbitrary PLC project introspection beyond what the ADS runtime actually exposes
- real symbol semantics without a real PLC/TwinCAT project

## Runtime decision
- **Runtime:** Python
- **Library:** `pyads`

Reason:
- ADS is Beckhoff’s native northbound surface for TwinCAT PLC runtimes.
- The repo is already Python-first.
- `pyads` is the most realistic Python bridge here and works on Windows via `TcAdsDll.dll` and on Linux via bundled `adslib.so`.
- It supports the exact local scope we need: connection, routes, symbol reads, raw ADS reads and symbol discovery.

## Important routing reality
ADS is not just `host + port`.
A real Beckhoff/TwinCAT deployment usually requires:
1. target IP / host
2. target **AMS Net ID**
3. target **AMS port** (commonly `851` for `TC3PLC1`)
4. a valid route from the client to the target
5. a valid route from the target back to the client

This connector can help shape route config and call pyads route helpers, but **real route success still depends on the Beckhoff environment**.

## Minimal config
```json
{
  "connector_id": "beckhoff_ads",
  "host": "192.168.1.50",
  "ams_net_id": "5.34.23.1.1.1"
}
```

## Optional config
```json
{
  "ams_port": 851,
  "timeout_seconds": 10,
  "connect_timeout_seconds": 10,
  "read_timeout_seconds": 10,
  "max_retries": 2,
  "retry_total_time_budget_seconds": 10,
  "retry_base_delay_seconds": 0.5,
  "retry_backoff_multiplier": 2.0,
  "retry_max_delay_seconds": 4.0,
  "preflight_on_connect": true,
  "dry_run": false,

  "set_local_ams_net_id": false,
  "local_ams_net_id": "1.2.3.4.1.1",
  "ensure_local_route": false,
  "ensure_remote_route": false,
  "local_hostname": "trim-client",
  "route_name": "trim-route",
  "route_username": "Administrator",
  "route_password": "env:BECKHOFF_ROUTE_PASSWORD",

  "symbol_catalog_path": "./docs/beckhoff_symbols.csv",
  "catalog_format": "auto",
  "catalog_delimiter": ",",
  "catalog_case_sensitive": false,
  "catalog_preview_limit": 25,

  "discover_symbol_limit": 50,
  "symbol_fetch_limit": 250,
  "discover_query": "MAIN.",

  "profiles": {
    "main": {
      "symbols": ["MAIN.bPumpRun", "MAIN.rTankLevel"],
      "domain": "production"
    }
  }
}
```

## Read operations
### 1) Symbol reads
Default operation is `read`.

Single symbol:
```json
{
  "symbol": "MAIN.bPumpRun"
}
```

Multiple symbols:
```json
{
  "symbols": [
    "MAIN.bPumpRun",
    {"symbol": "MAIN.rTankLevel", "plc_datatype": "REAL"}
  ]
}
```

With profile:
```json
{
  "profile": "main"
}
```

### 2) State inspection
```json
{
  "operation": "state"
}
```

### 3) Device info inspection
```json
{
  "operation": "device_info"
}
```

### 4) Raw ADS reads
Use this only when you know the ADS address and datatype.
```json
{
  "operation": "raw",
  "raw_items": [
    {
      "index_group": 16448,
      "index_offset": 0,
      "plc_datatype": "INT",
      "target": "%M0"
    }
  ]
}
```

## Supported PLC datatypes
Common scalar types:
- `BOOL`
- `BYTE`
- `WORD`
- `DWORD`
- `SINT`
- `USINT`
- `INT`
- `UINT`
- `DINT`
- `UDINT`
- `LINT`
- `ULINT`
- `REAL`
- `LREAL`
- `STRING`
- `WSTRING`

Simple array syntax is also supported when `pyads` exposes the matching array factory, e.g.:
- `INT[4]`
- `REAL[8]`
- `BOOL[16]`

## Discover behavior
`discover()` reports:
- connector scope and ADS routing notes
- current configured host / AMS details
- offline catalog preview when provided
- live ADS state/device info when available
- symbol preview from `get_all_symbols()` when available
- optional filtering by `discover_query`

## Offline symbol catalog
CSV or JSON catalogs are optional but useful for:
- dry-run examples
- alias resolution
- carrying symbol comments/types from exported engineering metadata

CSV example:
```csv
symbol,alias,plc_datatype,comment,group
MAIN.bPumpRun,pump_run,BOOL,Pump running bit,MAIN
MAIN.rTankLevel,tank_level,REAL,Tank level,MAIN
```

## Test behavior
`test()` returns:
- `configured` in dry-run mode
- `connected` in live mode, including best-effort state/device-info checks and symbol count when the runtime allows it

## Honest limitations
This connector is locally implemented as far as the repo can go **without a real Beckhoff/TwinCAT target**.

Still environment-dependent:
- reachable Beckhoff IPC / PLC / runtime
- real routes both directions
- real AMS Net IDs
- real symbols and datatypes
- real TwinCAT version/runtime behavior

That is the only meaningful remaining debt.
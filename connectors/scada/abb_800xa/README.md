# abb_800xa

- Category: scada
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Implemented transport: OPC UA northbound telemetry
- Optional metadata path: CSV/JSON tag catalog for `tag` / `aspect_path` resolution

## What this connector covers

This connector is implemented for **ABB Ability System 800xA deployments that expose a usable OPC UA endpoint** to northbound clients.

That is the most realistic and supportable path for this repo because 800xA spans DCS/SCADA/runtime/connectivity/historian capabilities, but the exact API surface depends heavily on licensed options, installed services, version, engineering choices and site customization.

Implemented locally:

- `connect`
- `test`
- `read`
- `discover`
- dry-run validation
- bounded retries/backoff via shared core policy
- partial reads
- current value reads
- historical reads **when the OPC UA endpoint exposes raw history**
- OPC UA security mode/policy handling
- profile-based read presets
- sanitized logging
- optional CSV/JSON catalog loading for ABB naming resolution

## What this connector does **not** claim to cover

This connector does **not** implement:

- classic OPC DA/DCOM client access
- direct ABB engineering/workplace/aspect APIs
- direct SQL coupling to Information Management / historian schemas
- write/command/ack flows
- guaranteed compatibility with every 800xA licensed module/version

If one of those paths becomes the real integration contract, it should live in a dedicated connector instead of overloading this one.

## Runtime decision

Runtime: **Python**

Library: **asyncua**

Why:

- already fits the repo runtime and OT connector style
- supports connect/test/read/discover locally with mocks and dry-run
- avoids Windows-only COM/DCOM dependencies
- keeps remaining uncertainty isolated to the real ABB environment

## Minimal config

```json
{
  "host": "800xa-gateway.local",
  "dry_run": true
}
```

## Recommended live config pattern

```json
{
  "endpoint": "opc.tcp://800xa-gateway.local:4840",
  "family": "system_800xa",
  "username": "opc_user",
  "password": "env:ABB_800XA_PASSWORD",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/run/secrets/client.der",
  "private_key_path": "/run/secrets/client.pem",
  "server_certificate_path": "/run/secrets/server.der",
  "read_max_nodes": 100,
  "discover_max_nodes": 200,
  "history_max_values": 500,
  "tag_catalog_path": "/data/abb-800xa-tags.csv",
  "profiles": {
    "unit10": {
      "domain": "production",
      "aspect_paths": [
        "PlantA.Area1.Unit10.Motor101.Speed",
        "PlantA.Area1.Unit10.Motor101.Run"
      ]
    }
  }
}
```

## Supported family hint values

- `system_800xa`
- `connectivity_server`
- `ac_800m_opcua`
- `history_when_exposed`
- `generic_opcua`

Important: `family` is a **guidance/coverage selector**, not a transport switch. The actual implemented transport remains **OPC UA**.

## Read query examples

Current value by aspect path:

```json
{
  "aspect_path": "PlantA.Area1.Unit10.Motor101.Speed"
}
```

Multiple current values:

```json
{
  "tags": [
    "PlantA.Area1.Unit10.Motor101.Speed",
    "PlantA.Area1.Unit10.Motor101.Run"
  ]
}
```

History read when exposed by the endpoint:

```json
{
  "operation": "history",
  "aspect_path": "PlantA.Area1.Unit10.Motor101.Speed",
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T01:00:00Z",
  "num_values": 100,
  "include_bounds": true
}
```

Profile-based query:

```json
{
  "profile": "unit10"
}
```

## Discover output

`discover()` returns:

1. notes explaining the implementation path
2. coverage notes explaining what is in/out of scope
3. optional catalog preview when a CSV/JSON catalog is loaded
4. a bounded browse preview of the OPC UA tree

## Catalog format

CSV/JSON catalogs can contain fields such as:

- `tag`
- `aspect_path`
- `node_id`
- `description`
- `site`
- `area`
- `controller`
- `aspect`
- `object`
- `attribute`
- `engineering_unit`
- `history_enabled`

Minimal CSV example:

```csv
tag,aspect_path,node_id,description,site,area,controller,aspect,engineering_unit,history_enabled
PlantA.Area1.Unit10.Motor101.Speed,PlantA.Area1.Unit10.Motor101.Speed,ns=3;s=PlantA.Area1.Unit10.Motor101.Speed,Motor speed,PlantA,Area1,AC800M-01,ProcessValue,rpm,true
PlantA.Area1.Unit10.Motor101.Run,PlantA.Area1.Unit10.Motor101.Run,ns=3;s=PlantA.Area1.Unit10.Motor101.Run,Motor running,PlantA,Area1,AC800M-01,Status,,false
```

## Real-environment prerequisites still required

- real ABB 800xA system/gateway/server exposing OPC UA
- real endpoint URL/path/port
- real credentials if anonymous auth is not allowed
- real certificates and trust chain if secure OPC UA is enabled
- real namespaces, node ids, tag names and aspect/object naming
- confirmation that the deployed version/license exposes the needed OPC UA and optional history features

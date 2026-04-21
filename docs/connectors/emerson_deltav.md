# Emerson DeltaV connector

## Integration route chosen
The connector is implemented for **Emerson DeltaV exposed through OPC UA**.
That includes either:
- a direct OPC UA endpoint associated with the DeltaV environment, or
- a gateway/tunnel/integration layer that republishes classic DeltaV OPC data as OPC UA.

This was chosen over native OPC DA/DCOM or proprietary historian/database paths because it is the most portable and locally testable route for this Python/Linux repository.

## Runtime
- **Runtime:** Python
- **Library:** `asyncua`

Why:
- matches the existing OT connector stack in the repo
- supports connect/test/read/discover locally
- avoids Windows-only COM/DCOM dependencies

## Supported scope
- connect
- test
- read
- discover
- OPC UA username/password auth when available
- OPC UA security configuration
- tag-to-node resolution through optional CSV/JSON catalog
- current value reads
- history reads when the target OPC UA server exposes raw history
- dry-run mode
- structured error reporting
- partial results

## Explicitly out of scope
- native DeltaV OPC DA/DCOM client access
- direct Continuous Historian / Event Chronicle / Batch Historian schema access
- proprietary DeltaV engineering/runtime APIs
- write/command operations

## Example config
```json
{
  "endpoint": "opc.tcp://deltav-gateway.local:4840",
  "username": "operator",
  "password": "env:DELTAV_PASSWORD",
  "read_max_nodes": 25,
  "discover_max_nodes": 50,
  "history_max_values": 500,
  "tag_catalog_path": "/data/deltav-tags.csv"
}
```

## Example current read
```json
{
  "operation": "current",
  "tags": ["Area1/UnitA/PIC-101/PV"]
}
```

## Example history read
```json
{
  "operation": "history",
  "tag": "Area1/UnitA/PIC-101/PV",
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T01:00:00Z",
  "num_values": 100,
  "include_bounds": true
}
```

## Local maturity statement
Local implementation is complete for configuration normalization, tag catalog loading, mocked live-session behavior, current/history read shaping, discovery, retries and tests.
The remaining uncertainty is strictly real-environment dependent: real DeltaV endpoint/gateway, credentials, namespace/tag model, security material, and version/licensing specifics.

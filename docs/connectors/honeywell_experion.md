# honeywell_experion

- Category: plc
- Runtime: python
- Status: implemented-locally-hardened
- Auth: credentials over OPC UA, with anonymous dry-run/lab support when the endpoint allows it
- Recommended library: asyncua

## Summary
This connector now implements the **most realistic local integration path for Honeywell Experion in this repo: northbound OPC UA**.

It is a specialized Honeywell-facing connector built on top of the repo's hardened OPC UA runtime, with explicit scope, point-oriented aliases, optional point catalogs and honest guardrails.

## Scope covered
Covered:
- Honeywell **Experion PKS / Experion LX / Experion server-class deployments** that expose a standard **OPC UA** endpoint
- `connect`, `test`, `read`, `discover`
- one-or-many point reads using:
  - `node_id` / `node_ids`
  - `tag` / `tags`
  - `point_name` / `point_names`
  - `point_id` / `point_ids`
  - `point_path` / `point_paths`
  - `profile`
- retry/backoff and reconnect on transient failures
- dry-run validation
- bounded browse/discovery
- CSV/JSON point catalogs for:
  - `point_name -> node_id`
  - `point_path -> node_id`
  - alias resolution
  - metadata enrichment on returned records
- sanitized logging and robust config validation

Not covered:
- proprietary Honeywell engineering/admin APIs
- historian-native APIs or report extraction
- alarm/event APIs
- writes/commands/subscriptions
- any claim of validation against a real customer Experion environment from this local machine

## Why this approach
For this repo, the most defendable path is **standard OPC UA**, not an invented or inaccessible proprietary SDK path.

Reasons:
- this repo is already Python-first
- `asyncua` is already a repo dependency
- there is already a hardened generic OPC UA implementation to build on
- OPC UA is the most realistic northbound integration surface for a local connector that can honestly support `connect/test/read/discover`
- proprietary Honeywell paths would leave too much of the connector blocked on unavailable runtime/licensing details

## Minimal config
```json
{
  "host": "experion-opcua.local",
  "port": 4840,
  "username": "opcuser",
  "password": "env:HONEYWELL_EXPERION_PASSWORD"
}
```

Using an explicit endpoint:
```json
{
  "endpoint": "opc.tcp://experion-opcua.local:4840",
  "username": "opcuser",
  "password": "env:HONEYWELL_EXPERION_PASSWORD"
}
```

## Useful optional config
```json
{
  "experion_family": "experion_pks",
  "integration_mode": "opcua",
  "site": "Plant-A",
  "system": "Experion-Cluster-1",
  "cluster": "ServerA",
  "point_namespace_hint": "Area1.Unit101",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der",
  "browse_root_node_ids": ["i=85"],
  "browse_max_depth": 2,
  "browse_max_children": 50,
  "discover_max_nodes": 200,
  "read_max_nodes": 100,
  "tag_catalog_path": "/data/honeywell-experion-points.csv",
  "catalog_format": "auto",
  "catalog_preview_limit": 50,
  "dry_run": false,
  "profiles": {
    "unit101": {
      "domain": "production",
      "point_names": [
        "Area1.Unit101.PV",
        "Area1.Unit101.MODE"
      ]
    }
  }
}
```

## Catalog example
```csv
point_name,point_path,node_id,description,area,unit,controller,engineering_unit,aliases
Area1.Unit101.PV,PlantA/Area1/Unit101/PV,ns=2;s=Area1.Unit101.PV,Process variable,Area1,Unit101,C200,bar,PV_ALIAS|POINT-101-PV
Area1.Unit101.MODE,PlantA/Area1/Unit101/MODE,ns=2;s=Area1.Unit101.MODE,Mode,Area1,Unit101,C200,,MODE_ALIAS
```

## Read examples
Single point by alias:
```json
{
  "point_name": "PV_ALIAS"
}
```

Multiple points by canonical names:
```json
{
  "point_names": [
    "Area1.Unit101.PV",
    "Area1.Unit101.MODE"
  ],
  "domain": "production"
}
```

Multiple points by asset-like paths:
```json
{
  "point_paths": [
    "PlantA/Area1/Unit101/PV",
    "PlantA/Area1/Unit101/MODE"
  ]
}
```

Profile:
```json
{
  "profile": "unit101"
}
```

## Result semantics
Returned records stay aligned with the generic OPC UA runtime and can additionally include Experion-friendly metadata when a catalog is loaded:
- `point_name`
- `point_path`
- `description`
- `area`
- `unit`
- `controller`
- `asset_path`
- `point_type`
- `engineering_unit`
- `history_enabled`
- `aliases`

This means the connector does not just return raw node ids when better mapping/tracing data is available locally.

## Discover semantics
`discover()` returns:
- scope notes explaining exactly what family/path is covered
- current configuration summary
- optional catalog preview
- a browse preview, either synthetic in dry-run or live from the OPC UA namespace

## Environment-dependent remainder
The only intended pending work after local implementation is:
- reachable real Experion OPC UA endpoint
- real credentials / permissions
- real certificates / trust-store setup
- real namespace layout and point node ids
- real deployed/licensed Experion edition and enabled interfaces

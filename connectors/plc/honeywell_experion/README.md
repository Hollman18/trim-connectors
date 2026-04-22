# honeywell_experion

- Category: plc
- Status: implemented-locally-hardened
- Runtime: python
- Auth: credentials over OPC UA, with anonymous dry-run/lab support when the endpoint allows it
- Recommended library: asyncua

## Summary
This connector implements the most realistic local integration path for Honeywell Experion in this repo: **northbound OPC UA**.

It is a specialized Honeywell-facing connector built on top of the hardened generic OPC UA runtime, with:
- Experion-oriented config aliases
- point-oriented read aliases
- optional CSV/JSON point catalogs
- metadata enrichment for returned records
- honest scope boundaries

## Scope covered
Covered:
- Honeywell **Experion PKS / Experion LX / Experion server-class deployments** that expose a standard **OPC UA** endpoint
- `connect`, `test`, `read`, `discover`
- reads via `node_id`, `tag`, `point_name`, `point_id`, `point_path` and plural variants
- profiles using point-oriented aliases
- retry/backoff and reconnect on transient failures
- dry-run validation
- bounded browse/discovery
- CSV/JSON point catalogs for `point_name -> node_id`, `point_path -> node_id`, alias resolution and richer metadata

Not covered:
- proprietary Honeywell engineering/admin APIs
- historian-native APIs
- alarm/event APIs
- writes/commands/subscriptions
- fake claims of validation against a real customer Experion deployment

## Minimal config
```json
{
  "host": "experion-opcua.local",
  "port": 4840,
  "username": "opcuser",
  "password": "env:HONEYWELL_EXPERION_PASSWORD"
}
```

## Useful optional config
```json
{
  "endpoint": "opc.tcp://experion-opcua.local:4840",
  "experion_family": "experion_pks",
  "site": "Plant-A",
  "system": "Experion-Cluster-1",
  "cluster": "ServerA",
  "point_namespace_hint": "Area1.Unit101",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der",
  "tag_catalog_path": "/data/honeywell-experion-points.csv",
  "catalog_preview_limit": 50,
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

By asset-like path:
```json
{
  "point_path": "PlantA/Area1/Unit101/PV"
}
```

By profile:
```json
{
  "profile": "unit101"
}
```

## Result enrichment
When a catalog is loaded, returned records can include:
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

## Real-world remainder
Only environment-dependent validation remains pending:
- a reachable real Experion OPC UA endpoint
- real credentials and permissions
- real certificates/trust-store setup
- real namespace layout and point ids
- actual licensed/deployed Experion variant and exposure model

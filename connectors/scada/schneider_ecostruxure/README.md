# schneider_ecostruxure

- Category: scada
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Implemented transport: OPC UA northbound telemetry

## What this connector covers
This connector is implemented for **Schneider Electric EcoStruxure deployments that expose a standard OPC UA endpoint** to northbound clients.

Strengthened runtime-facing behavior now includes:
- advisory `preflight_on_connect`
- richer `test()` metadata (endpoint/namespaces/Objects + matched namespace hints)
- `read()` metadata friendly for result mapping and traceability
- bounded `discover()` with family notes + preflight metadata

## What this connector does not claim to cover
- proprietary Schneider family-specific APIs
- engineering/deployment/configuration writes
- SmartConnector-style or historian/reporting APIs that need a different transport contract

## Minimal config
```json
{
  "host": "ecostruxure-gateway.local",
  "port": 4840,
  "family": "generic_opcua",
  "dry_run": true
}
```

## Recommended live config pattern
```json
{
  "endpoint": "opc.tcp://ecostruxure-gateway.local:4840",
  "family": "machine_expert",
  "username": "opc_user",
  "password": "env:ECOSTRUXURE_PASSWORD",
  "preflight_on_connect": true,
  "namespace_hints": ["Schneider", "EcoStruxure"]
}
```

## Real-environment prerequisites still required
- real Schneider EcoStruxure system/gateway/server exposing OPC UA
- real endpoint URL/path/port
- real credentials if anonymous auth is not allowed
- real certificates and trust chain if secure OPC UA is enabled
- real namespaces, node ids/tags, and product-specific browse model
- confirmation that the deployed product/license actually exposes OPC UA

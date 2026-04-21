# schneider_ecostruxure

- Category: scada
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Implemented transport: OPC UA northbound telemetry

## What this connector covers

This connector is implemented for **Schneider Electric EcoStruxure deployments that expose a standard OPC UA endpoint** to northbound clients.

That is the most realistic and supportable integration path for this repo because EcoStruxure is a broad product family and the exact HTTP/API surface changes a lot depending on the specific product (Machine Expert, Power Operation, Building Operation, Geo SCADA, PME, gateways, optional modules, licenses, and project customization).

Implemented locally:

- `connect`
- `test`
- `read`
- `discover`
- dry-run validation
- bounded retries/backoff
- partial reads
- reconnect on transient read failures
- OPC UA security mode/policy handling
- profile-based read presets
- sanitized logging

## What this connector does **not** claim to cover

This connector does **not** implement proprietary Schneider family-specific APIs such as:

- custom REST endpoints
- SOAP/web services
- SmartConnector-style integrations
- engineering/deployment/configuration writes
- product-specific historians/reporting APIs

If one of those paths becomes the required integration target, it should live in a dedicated connector instead of overloading this one.

## Runtime decision

Runtime: **Python**

Library: **asyncua**

Why:

- already present in `requirements/ot.txt`
- already used successfully by the hardened generic `opcua` connector in this repo
- good fit for local completion with dry-run/unit-test coverage
- avoids inventing unsupported Schneider-specific SDK dependencies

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
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/run/secrets/client.der",
  "private_key_path": "/run/secrets/client.pem",
  "server_certificate_path": "/run/secrets/server.der",
  "browse_root_node_ids": ["i=85"],
  "browse_max_depth": 2,
  "discover_max_nodes": 200,
  "read_max_nodes": 100,
  "namespace_hints": ["Schneider", "EcoStruxure"],
  "profiles": {
    "line_1": {
      "domain": "production",
      "node_ids": [
        "ns=4;s=Application.GVL.Line1.Speed",
        "ns=4;s=Application.GVL.Line1.State"
      ]
    }
  }
}
```

## Supported family hint values

- `generic_opcua`
- `machine_expert`
- `power_operation`
- `building_operation`
- `geo_scada`
- `power_monitoring_expert`

Important: `family` is a **guidance/coverage selector**, not a transport switch. The actual implemented transport here remains **OPC UA**.

## Read query examples

Single node:

```json
{
  "node_id": "ns=4;s=Application.GVL.Line1.Speed"
}
```

Multiple nodes:

```json
{
  "domain": "production",
  "node_ids": [
    "ns=4;s=Application.GVL.Line1.Speed",
    "ns=4;s=Application.GVL.Line1.State"
  ]
}
```

Profile-based query:

```json
{
  "profile": "line_1"
}
```

## Discover output

`discover()` returns:

1. notes explaining the implementation scope
2. coverage notes explaining what is in/out of scope
3. a bounded browse preview of the OPC UA tree

## Real-environment prerequisites still required

- real Schneider EcoStruxure system/gateway/server exposing OPC UA
- real endpoint URL/path/port
- real credentials if anonymous auth is not allowed
- real certificates and trust chain if secure OPC UA is enabled
- real namespaces, node ids/tags, and product-specific browse model
- confirmation that the deployed product/license actually exposes OPC UA

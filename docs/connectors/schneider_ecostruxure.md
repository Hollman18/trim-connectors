# schneider_ecostruxure

- Category: scada
- Runtime: python
- Auth: credentials
- Recommended library/SDK: asyncua
- License status: review
- Local maturity: implemented-locally-hardened

## Integration decision

**Chosen path:** Schneider Electric EcoStruxure via **standard OPC UA northbound exposure**.

### Why this path

EcoStruxure is not one single product/API. It is an umbrella spanning multiple Schneider Electric families with different integration surfaces depending on edition, licensed modules, gateway topology, and project customization.

Examples of realistic possibilities in the real world include:

- OPC UA server/gateway exposure
- proprietary REST or web-service endpoints
- product-specific middleware/connectors
- engineering/runtime APIs tied to a specific family

For this repo, the most defensible implementation that can be completed locally to a high standard is the **OPC UA path**, because:

- it is a real industrial northbound pattern used across multiple Schneider contexts
- it matches the repo's existing OT/SCADA connector architecture
- it is testable locally without inventing fake Schneider-only SDKs
- it keeps the only remaining debt where it belongs: live environment validation

## Concrete scope covered

This connector covers **only** EcoStruxure deployments that expose a usable OPC UA endpoint to Trim.

That includes scenarios such as:

- EcoStruxure runtimes/gateways with OPC UA enabled
- Schneider-scoped namespaces exposed through a generic OPC UA server
- northbound reads/browse/test workflows over `opc.tcp://...`

### Family guidance supported in config

The connector accepts a `family` hint for documentation and operational clarity:

- `generic_opcua`
- `machine_expert`
- `power_operation`
- `building_operation`
- `geo_scada`
- `power_monitoring_expert`

This does **not** switch to another protocol. It only clarifies the intended deployment profile while the implementation remains OPC UA.

## Not covered

The following are explicitly out of scope for this connector:

- proprietary family-specific REST/SOAP/web-service APIs
- SmartConnector-style paths
- engineering/project deployment actions
- configuration writes/commissioning flows
- historians/reporting APIs that require a different transport contract
- any claim that every EcoStruxure product exposes the same northbound interface

## Runtime choice

**Python + asyncua**

Reasons:

- `asyncua` is already part of the repo OT dependency set
- the repo already contains a hardened generic OPC UA connector that proved the local pattern
- Python is already the runtime used by peer OT/SCADA connectors in this codebase
- best tradeoff between realistic industrial connectivity and locally verifiable implementation

## Implemented behavior

### connect

- resolves config and env-backed secrets
- accepts `host` + `port` + optional `path` or a full `endpoint`
- supports anonymous or username/password sessions
- supports optional OPC UA secure mode/policy with certificate material
- configures retry/backoff budget
- stores Schneider/EcoStruxure family metadata
- uses sanitized structured logging

### test

- in dry-run mode, reports configured transport/family/endpoint
- in live mode, inspects endpoint count, namespace preview, and root object availability
- reports matched `namespace_hints` when provided

### read

Inherited from the hardened OPC UA implementation:

- single or multi-node reads
- `node_id`, `tag`, `node_ids`, `tags`
- partial-result handling
- reconnect on transient failures
- profile-based read presets
- schema-compatible payloads

### discover

- explains connector scope and EcoStruxure coverage limits
- provides dry-run preview nodes
- performs bounded live browse over configured roots
- limits depth, child fan-out, and overall node count

## Example config

```json
{
  "endpoint": "opc.tcp://ecostruxure.local:4840",
  "family": "power_operation",
  "username": "opc_user",
  "password": "env:ECOSTRUXURE_PASSWORD",
  "browse_root_node_ids": ["i=85"],
  "browse_max_depth": 2,
  "discover_max_nodes": 200,
  "profiles": {
    "main_feeder": {
      "domain": "energy",
      "node_ids": [
        "ns=2;s=Devices.MainBreaker.Status",
        "ns=2;s=Devices.MainBreaker.ActivePower"
      ]
    }
  }
}
```

## Local validation status

Local implementation is complete for code-path quality:

- config normalization
- connect/test/read/discover behavior
- dry-run mode
- family coverage notes
- manifest/doc alignment
- unit-test coverage with fake OPC UA clients/nodes

What remains pending is only what cannot be created locally:

- real Schneider endpoint reachability
- real credentials/certificates
- real namespace/node mapping
- confirmation of exact product/license exposure in the target site

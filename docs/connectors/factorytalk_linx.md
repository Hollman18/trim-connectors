# factorytalk_linx

- Category: scada
- Status: implemented-v2-hardened
- Runtime: python
- Auth: credentials
- Recommended library: asyncua
- Covered family: FactoryTalk Linx / FactoryTalk Linx Gateway via northbound OPC UA exposure

## Summary
This connector does **not** claim to cover every proprietary Rockwell/FactoryTalk surface.
It is intentionally implemented for the **FactoryTalk Linx OPC UA exposure** where a standard northbound OPC UA endpoint is the most realistic integration surface for this repository.

That choice is deliberate:
- it is a real deployment pattern for upstream read/browse access
- it is standard and mockable through OPC UA
- it supports robust local implementation of `connect`, `test`, `read`, and `discover`
- it avoids pretending that vendor-only Windows SDK/admin surfaces were locally validated when they were not

## Investigated integration paths
### 1) Native vendor SDK / COM / .NET paths
Rejected for this connector because they are much more Windows/runtime/license dependent and not realistically verifiable end-to-end in this repo without a real installation.

### 2) REST/HTTP admin surfaces
Rejected as primary data path because they are not a stable, documented, generic northbound telemetry surface suitable for a mature read/discover connector claim.

### 3) FactoryTalk Linx / Linx Gateway OPC UA exposure
Chosen. This is the cleanest path to high local maturity with the least fake surface area.

## Runtime decision
**Python + asyncua** was chosen because the covered integration path is OPC UA-first and the repo already contains a hardened generic OPC UA implementation pattern that can be reused safely.

## Supported operations
- `connect`
- `test`
- `read`
- `discover`
- single-tag and multi-tag reads
- profile-based reads
- dry-run previews
- bounded namespace browse/discovery
- retry/backoff on transient failures
- reconnect on transient read failure
- structured auth/config/read error mapping

## Config notes
The connector accepts standard OPC UA fields plus FactoryTalk Linx-friendly aliases such as:
- `factorytalk_linx_endpoint`
- `linx_endpoint`
- `linx_gateway_endpoint`
- `factorytalk_linx_host`
- `linx_host`
- `factorytalk_linx_port`
- `linx_port`

It also enforces explicit scope through:
- `factorytalk_linx_family` → supports `linx`, `linx_gateway`
- `factorytalk_linx_surface` → supports only `opcua`-equivalent values

Any attempt to use this connector as if it covered a non-OPC-UA Linx surface is rejected by scope validation.

## What is out of scope
- proprietary FactoryTalk Linx admin/config APIs
- FactoryTalk View native runtime APIs
- OPC DA/DCOM native clients
- writes/commands to OT systems
- any Rockwell surface that is not the exposed OPC UA endpoint

## Real-world dependencies still required
- reachable FactoryTalk Linx / Linx Gateway OPC UA deployment
- valid credentials and enabled auth/security mode
- real node ids, namespace layout, and tag visibility
- environment-specific certificate/trust validation

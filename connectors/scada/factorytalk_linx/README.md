# factorytalk_linx

FactoryTalk Linx connector implemented with **explicit scope: northbound OPC UA exposure from FactoryTalk Linx / FactoryTalk Linx Gateway**.

## What this connector actually covers
FactoryTalk Linx is not a clean public REST product surface for plant telemetry in the way a generic HTTP API connector would need.
For this repo, the most realistic and locally-completable path is:
- **FactoryTalk Linx / FactoryTalk Linx Gateway**
- northbound access through a standard **OPC UA server endpoint**
- OPC UA reads and browse/discovery using standard client flows

This is the part of the Linx ecosystem that can be implemented robustly in Python and validated locally without depending on Windows-only vendor SDKs or proprietary admin APIs.

## Why this path was chosen
Investigated options:
1. **Native vendor SDK / .NET / COM paths**  
   Too Windows-tied, license-sensitive, and not realistically testable locally in this repo.
2. **REST/HTTP admin surfaces**  
   Not a stable, broadly documented northbound telemetry surface suitable for a connector claiming read/discover maturity.
3. **OPC UA exposure from Linx / Linx Gateway**  
   Best fit for this repo: standard protocol, already aligned with existing OT connector patterns, mockable, and supports connect/test/read/discover cleanly.

Verdict: this connector is intentionally scoped to **FactoryTalk Linx via OPC UA**.

## Runtime choice
**Python + asyncua**

Why:
- the covered integration surface is OPC UA, not proprietary Windows UI automation or a fake REST wrapper
- excellent local testability with mocked OPC UA clients
- clean reuse of the hardened generic OPC UA implementation already present in the repo
- supports anonymous, username/password, and secure OPC UA sessions

## Covered locally
- `connect`: config normalization, Linx-specific aliases, endpoint construction, auth/security setup
- `test`: validates dry-run configuration or active OPC UA connectivity metadata
- `read`: single/multi-tag reads, profile-based reads, partial results, reconnect on transient failures
- `discover`: bounded browse of the exposed OPC UA namespace
- retries, structured error mapping, safe logging, dry-run support

## Explicitly out of scope
- proprietary FactoryTalk Linx admin/config APIs
- FactoryTalk View native runtime objects
- OPC DA/DCOM
- writes/commands back into OT systems
- any Rockwell surface that is not the exposed OPC UA endpoint

## Minimal config
```json
{
  "host": "factorytalk-linx.company.local",
  "port": 4840,
  "username": "svc_trim",
  "password": "env:FACTORYTALK_LINX_PASSWORD"
}
```

## Alias-friendly config
```json
{
  "factorytalk_linx_host": "factorytalk-linx.company.local",
  "factorytalk_linx_port": 4840,
  "factorytalk_linx_family": "linx_gateway",
  "factorytalk_linx_surface": "opcua",
  "username": "svc_trim",
  "password": "env:FACTORYTALK_LINX_PASSWORD",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem"
}
```

Accepted aliases include:
- `factorytalk_linx_endpoint`, `linx_endpoint`, `linx_gateway_endpoint` -> `endpoint`
- `factorytalk_linx_host`, `linx_host`, `linx_gateway_host` -> `host`
- `factorytalk_linx_port`, `linx_port`, `linx_gateway_port` -> `port`
- `factorytalk_linx_path`, `linx_path`, `linx_gateway_path` -> `path`
- `client_certificate_path` -> `certificate_path`
- `client_private_key_path` -> `private_key_path`

## Read examples
Single tag:
```python
connector.read({
  "node_id": "ns=2;s=[Shortcut]Program:MainProgram.Tag1"
})
```

Multiple tags:
```python
connector.read({
  "node_ids": [
    "ns=2;s=[Shortcut]Program:MainProgram.Tag1",
    "ns=2;s=[Shortcut]Program:MainProgram.Tag2"
  ],
  "domain": "production"
})
```

Profile-based read:
```python
connector.read({
  "profile": "line_1"
})
```

## Discovery
`discover()` returns:
- coverage notes and scope statement
- browse preview of the configured OPC UA namespace roots
- bounded discovery metadata (`browse_max_depth`, `browse_max_children`, `discover_max_nodes`)

## Remaining real-environment dependencies
Local implementation is complete, but live validation still depends on:
- reachable FactoryTalk Linx / Linx Gateway OPC UA endpoint
- real credentials and enabled auth/security mode on the target server
- actual node ids, namespace layout, and tag visibility
- real certificates/trust configuration if secure OPC UA is enabled

## Maturity statement
This connector is **locally hardened and functionally complete for the covered scope**.
The only intended remaining gap is validation against a real FactoryTalk Linx OPC UA deployment.

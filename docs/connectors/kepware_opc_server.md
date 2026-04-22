# kepware_opc_server

- Category: scada
- Runtime: python
- Auth: anonymous or credentials over OPC UA, optional certificate-based OPC UA security
- Recommended library/SDK: asyncua
- Status: implemented-v2-hardened
- Compatibility status: local validated, remote Kepware validation pending

## Purpose
Use this connector when Kepware/KEPServerEX is exposing process data through **OPC UA** and you want Trim to connect to that northbound endpoint.

## Kepware vs OPC UA vs other protocols
This is the key architectural point:

- **Kepware / KEPServerEX** is an industrial connectivity platform.
- It commonly talks to PLCs and field devices using many **southbound** protocols.
- It can then expose those unified tags upstream through **northbound** interfaces such as OPC UA.
- This connector is for that **northbound OPC UA interface**.

So:
- if the plant uses Modbus/Siemens/EtherNet-IP underneath, Kepware may already normalize that for you
- this connector does **not** re-implement those device protocols
- this connector does **not** target classic OPC DA/COM
- this connector does **not** target optional admin/configuration APIs as the main transport

## Why Python + asyncua
Chosen because it is the best fit for the current repo and for Kepware’s realistic access path:
- repo is Python-native
- `asyncua` is already a repo dependency for OT connectors
- it supports OPC UA connect/read/browse/security flows
- it is cross-platform and avoids Windows-only OPC DA/COM coupling

## Implemented capabilities
- build endpoint from `host`/`port` or use `endpoint`
- derive `host` from `endpoint` when only the endpoint URL is provided
- anonymous or username/password session auth
- secure session options via OPC UA security policy + certificates
- structured `test()` response with endpoint preview, namespace preview and a basic `Objects` browse signal
- `read()` for one or many node ids/tags
- profile-based reads
- result metadata that echoes requested node ids to make mapping/debugging friendlier
- partial-success responses when some nodes fail
- `discover()` browse preview from one or more roots with depth/children/node-count limits
- retry/backoff and reconnect attempt on transient read failures
- redacted logs for secrets

## Config shape
Minimal:
```json
{
  "host": "192.168.1.10",
  "port": 49320,
  "username": "opcuser",
  "password": "env:KEPWARE_PASSWORD"
}
```

Anonymous:
```json
{
  "host": "192.168.1.10",
  "port": 49320
}
```

Secure OPC UA:
```json
{
  "endpoint": "opc.tcp://192.168.1.10:49320",
  "username": "opcuser",
  "password": "env:KEPWARE_PASSWORD",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der"
}
```

Useful optional fields:
- `timeout_seconds`
- `session_timeout_seconds`
- `browse_root_node_ids`
- `browse_max_depth`
- `browse_max_children`
- `discover_max_nodes`
- `read_max_nodes`
- `profiles`
- retry tuning fields from the base framework

## Read query examples
Single node:
```json
{
  "node_id": "ns=2;s=Channel1.Device1.Tag1"
}
```

Multiple nodes:
```json
{
  "node_ids": [
    "ns=2;s=Channel1.Device1.Tag1",
    "ns=2;s=Channel1.Device1.Tag2"
  ],
  "domain": "production"
}
```

Profile:
```json
{
  "profile": "line_1"
}
```

## Discover semantics
`discover()` returns:
- an explicit note payload describing Kepware ⇄ OPC UA scope
- a browse preview from configured roots
- parent/child traceability fields (`parent_node_id`, `depth`) for navigation-friendly mapping
- bounded traversal metadata (`browse_max_depth`, `browse_max_children`, `discover_max_nodes`, `count`)

Default root is OPC UA `Objects` (`i=85`).

## Practical Kepware notes
- Default OPC UA port is commonly **49320**.
- Anonymous access may be disabled in production.
- Real installations often restrict visible branches/tags by user role.
- Real node ids usually depend on Kepware channel/device/tag hierarchy.
- Secure deployments may require trust-store work on both client and server side.

## What remains environment-dependent
Only these should remain pending after local implementation:
- live TCP reachability to the target Kepware server
- real credentials / user permissions
- real certificate chain / trust configuration
- real namespace indexes and tag node ids
- confirmation of enabled Kepware OPC UA endpoints/security policies
- confirmation that the visible browse tree and tag naming in the real server match the expected channel/device/tag hierarchy

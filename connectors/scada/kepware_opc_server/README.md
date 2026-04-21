# kepware_opc_server

- Category: scada
- Status: implemented
- Auth: credentials / anonymous / OPC UA certificate-based security
- Recommended library: asyncua

## Purpose
This connector talks to **Kepware KEPServerEX through its OPC UA server interface**.

That distinction matters:
- **Kepware is not itself “the PLC protocol”**. Kepware is the aggregation/gateway layer.
- Kepware usually speaks many southbound protocols to devices (Modbus, Ethernet/IP, Siemens, BACnet, etc.).
- This connector only uses the **northbound OPC UA endpoint exposed by Kepware**.
- If a deployment uses optional Kepware administrative/web modules, those are separate concerns and are **not** the data path implemented here.

## What is implemented
- `connect`
  - accepts `endpoint` directly or builds it from `host` + `port` + optional `path`
  - supports anonymous or username/password OPC UA sessions
  - supports secure OPC UA session setup via `security_mode`, `security_policy`, `certificate_path`, `private_key_path`
  - retry/backoff for transient connection failures
- `test`
  - validates dry-run configuration or active connectivity
  - returns endpoint/security metadata and endpoint preview when available
- `read`
  - reads one or many OPC UA node ids/tags
  - supports profile-based reads
  - partial success when some nodes fail and others succeed
  - structured records with value, quality, timestamps, browse/display names
- `discover`
  - browses configured root nodes recursively
  - returns browse previews and explicit notes about Kepware ↔ OPC UA scope
- config/error/logging
  - env-driven secrets supported through base framework
  - redacted logging for sensitive fields
  - structured config/read/discover errors

## Minimal config
```json
{
  "host": "192.168.1.10",
  "port": 49320,
  "username": "opcuser",
  "password": "env:KEPWARE_PASSWORD"
}
```

## Anonymous config
```json
{
  "host": "192.168.1.10",
  "port": 49320
}
```

## Explicit endpoint config
```json
{
  "endpoint": "opc.tcp://192.168.1.10:49320",
  "username": "opcuser",
  "password": "env:KEPWARE_PASSWORD"
}
```

## Secure OPC UA config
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

## Read examples
Single tag:
```json
{
  "node_id": "ns=2;s=Channel1.Device1.Tag1"
}
```

Multiple tags:
```json
{
  "node_ids": [
    "ns=2;s=Channel1.Device1.Tag1",
    "ns=2;s=Channel1.Device1.Tag2"
  ],
  "domain": "production"
}
```

Profile-based read:
```json
{
  "profile": "line_1"
}
```

## Profiles
Profiles are lightweight named read templates stored in config:
```json
{
  "profiles": {
    "line_1": {
      "domain": "production",
      "node_ids": [
        "ns=2;s=Channel1.Device1.Tag1",
        "ns=2;s=Channel1.Device1.Tag2"
      ]
    }
  }
}
```

## Discover behavior
`discover()` browses from configured root node ids, defaulting to OPC UA `Objects` (`i=85`).

Useful config:
- `browse_root_node_ids`
- `browse_max_depth`
- `browse_max_children`

## Runtime decision
**Python + asyncua** is the most practical choice here because:
- repo runtime is already Python
- `asyncua` is already part of OT requirements in this repo
- it supports standard OPC UA client operations needed locally: connect, auth, secure sessions, reads, browse/discover
- it avoids depending on Windows-only OPC DA or COM layers

## Important limitations
What this connector can do locally without a real Kepware environment:
- validate config building and endpoint construction
- validate auth/security parameter handling
- validate read/discover logic against mocked OPC UA clients
- validate retries, partial failures, and schema compliance

What cannot be completed without real Kepware:
- confirming actual node namespace and tag naming
- validating real server certificates and trust store setup
- validating exact enabled endpoints/security modes on the target Kepware instance
- validating real user permissions and channel/device/tag visibility

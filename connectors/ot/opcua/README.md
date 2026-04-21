# opcua

- Category: ot
- Status: implemented-v2-hardened
- Runtime: python
- Auth: anonymous or credentials over OPC UA, optional certificate-based OPC UA security
- Recommended library: asyncua

## Summary
This is the **generic base OPC UA connector** for the repo.
Use it when a PLC, gateway, SCADA layer, historian or industrial application exposes data through a standard **OPC UA server endpoint** and you want a reusable northbound integration path.

This connector is intentionally **generic and transversal**:
- it does not depend on one vendor product line
- it provides the common building block for OT catalog coverage
- product-specific connectors can still exist when they add product semantics beyond plain OPC UA

## Scope
Covered:
- connect/test/read/discover over OPC UA
- anonymous sessions or username/password auth
- optional OPC UA security string setup
- one-or-many node reads
- profile-based reads
- partial-success handling
- retry/backoff and reconnect on transient read failures
- browse preview from configured roots
- dry-run support for local testing

Not covered:
- classic OPC DA/DCOM
- writes/commands/subscriptions
- product-specific engineering/admin APIs
- validation against a real plant endpoint from this local environment

## Minimal config
```json
{
  "host": "192.168.1.20",
  "port": 4840,
  "username": "opcuser",
  "password": "env:OPCUA_PASSWORD"
}
```

Anonymous:
```json
{
  "host": "192.168.1.20",
  "port": 4840
}
```

Secure OPC UA:
```json
{
  "endpoint": "opc.tcp://192.168.1.20:4840",
  "username": "opcuser",
  "password": "env:OPCUA_PASSWORD",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der"
}
```

## Read examples
Single node:
```json
{
  "node_id": "ns=2;s=Line1.Temperature"
}
```

Multiple nodes:
```json
{
  "node_ids": [
    "ns=2;s=Line1.Temperature",
    "ns=2;s=Line1.State"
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
- a note payload clarifying generic OPC UA scope
- a browse preview from one or more configured roots

Default root is OPC UA `Objects` (`i=85`).

## Environment-dependent remainder
The only acceptable pending work after local implementation is:
- live TCP reachability to the real OPC UA server
- real credentials / permissions
- real certificates / trust-store setup
- real namespaces and node ids

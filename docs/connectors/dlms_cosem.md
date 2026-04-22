# dlms_cosem

## Summary
DLMS/COSEM connector for energy meters and gateways, implemented in Python around the `dlms-cosem` library boundary.

## Why this runtime
Python is the right fit for this repo and for local hardening. The selected library is `dlms-cosem` because it is Python-native and explicitly supports:
- blocking TCP wrapper mode
- HDLC over serial
- protocol/authentication state management
- GET / GET.WITH_LIST semantics
- security plumbing for no-auth, LLS and HLS variants

`gurux-dlms` was considered, but its GPLv2 licensing is a worse fit for this repository. `dlms-cosem` remains the more practical default here, while its exact commercial/license posture should still be reviewed before any production claim.

## Implementation scope
Covered locally:
- `connect`
- `test`
- `read`
- `discover`
- dry-run mode
- profiles / point bundles
- retries / reconnect
- structured config validation
- honest discovery semantics
- unit tests with fake live client

Covered transports:
- `tcp` → direct DLMS wrapper over TCP
- `serial` → HDLC over serial
- `gateway` → HDLC over TCP for socket-exposing concentrators / terminal servers

## Read model
A point/read is normalized as:
- `interface` or `class_id`
- `obis`
- `attribute`
- optional `name`
- optional `engineering_unit`
- optional `scale` / `offset`
- optional profile wrapping via `profile`

Example:
```json
{
  "interface": "register",
  "obis": "1.0.1.8.0.255",
  "attribute": 2,
  "name": "active_energy_import_total",
  "engineering_unit": "kWh"
}
```

## Discovery behavior
This connector does **not** pretend to discover the correct business meaning of a meter by itself.

What it can do:
- expose supported transports and common DLMS objects
- show configured profiles
- expose session semantics and preflight summary metadata
- optionally list association-view objects when live access is available

What still needs real-world knowledge:
- exact OBIS codes enabled on the meter
- access rights per object/attribute
- scaler/unit interpretation when vendor profile differs
- security keys and invocation-counter handling

## Config guidance
### Public/TCP
```json
{
  "host": "192.168.1.50",
  "transport": "tcp",
  "auth_mode": "none"
}
```

### Serial/HDLC
```json
{
  "transport": "serial",
  "serial_port": "/dev/ttyUSB0",
  "baudrate": 9600,
  "client_logical_address": 16,
  "server_logical_address": 1,
  "server_physical_address": 1
}
```

### Gateway / HDLC over TCP
```json
{
  "transport": "gateway",
  "host": "10.10.10.20",
  "port": 4059,
  "client_logical_address": 16,
  "server_logical_address": 1,
  "server_physical_address": 17
}
```

### HLS GMAC
```json
{
  "host": "192.168.1.50",
  "auth_mode": "hls_gmac",
  "security_suite": 0,
  "client_system_title_hex": "4d4d4d0000000001",
  "authentication_key_hex": "00112233445566778899aabbccddeeff",
  "encryption_key_hex": "00112233445566778899aabbccddeeff"
}
```

## Test strategy
Local tests validate:
- transport normalization
- auth requirements
- OBIS/interface validation
- dry-run behavior
- profile mode
- live fake-client reads
- partial failure handling
- reconnect path on transient errors
- discover honesty and association-view formatting

## Limitations
- no write/action contract exposed yet
- no selective-access/range-descriptor interface exposed at connector API level
- no field evidence in this repo yet
- no vendor-specific OBIS catalogs bundled as truth

## Maturity
**implemented-v2-hardened locally**

That means:
- strong local code path
- strong local tests
- transport/auth/auth config covered
- honest limitations documented

It does **not** yet mean:
- lab-tested against a real meter
- field-tested against gateway diversity
- production-ready without license and field validation

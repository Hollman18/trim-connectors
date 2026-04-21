# profinet

- Category: ot
- Runtime: python
- Auth: ip_port
- Recommended library/SDK: `asyncua` for OPC UA northbound, `pymodbus` for Modbus TCP northbound
- Compatibility: gateway-only
- Manifest: `manifests/profinet.json`

## Purpose

This connector is the honest implementation path for **PROFINET in this repo**: it does **not** claim universal native PROFINET IO controller/device access from Python. Instead, it connects to a **gateway that exposes PROFINET data northbound** through a modern interface the repo can realistically support locally:

- **OPC UA** (`gateway_protocol=opcua`) — recommended default
- **Modbus TCP** (`gateway_protocol=modbus_tcp`) — practical fallback when the gateway exports register maps instead of an OPC UA address space

That means the connector covers:

- connect to the gateway
- test the gateway northbound path
- read configured points/nodes/registers
- discover exposed browse structures or templates

It does **not** mean:

- generic PROFINET controller stack support
- direct DCP/RT/IRT handling for arbitrary PROFINET devices
- automatic semantic decoding of every GSDML/device profile

## Runtime decision

**Python** was chosen because this repo is already Python-based and already has mature local implementations for:

- `connectors/ot/opcua`
- `connectors/ot/modbus_tcp`

`profinet` reuses those hardened pieces instead of inventing a fragile pseudo-native PROFINET implementation.

## Why OPC UA as the primary path

For brownfield OT integration, PROFINET is commonly surfaced northbound through gateways, PLC runtimes, IPCs, edge boxes, or protocol converters that expose the process image over OPC UA or Modbus TCP. For this repo, **OPC UA is the most defensible primary approach** because it provides:

- richer metadata
- browse/discovery semantics
- per-node quality/timestamps
- better long-term interoperability than raw register maps

`Modbus TCP` remains supported because many installed gateways expose PROFINET data that way and it is straightforward to validate locally with the repo's existing implementation.

## Supported configuration

### Common

```json
{
  "host": "192.168.10.50",
  "gateway_protocol": "opcua",
  "port": 4840,
  "gateway_family": "helmholz-pn-mbgateway",
  "vendor": "helmholz",
  "profinet_network": "line-a",
  "device_alias": "pn-gw-01",
  "timeout_seconds": 15,
  "max_retries": 2,
  "dry_run": true
}
```

### OPC UA gateway

```json
{
  "host": "192.168.10.50",
  "gateway_protocol": "opcua",
  "port": 4840,
  "endpoint": "opc.tcp://192.168.10.50:4840",
  "security_mode": "None",
  "security_policy": "None",
  "browse_root_node_ids": ["i=85"],
  "profiles": {
    "line_1": {
      "domain": "telemetry",
      "node_ids": [
        "ns=2;s=Line1.Speed",
        "ns=2;s=Line1.State"
      ]
    }
  }
}
```

### Modbus TCP gateway

```json
{
  "host": "192.168.10.60",
  "gateway_protocol": "modbus_tcp",
  "port": 502,
  "unit": 1,
  "address_base": "zero",
  "profiles": {
    "line_1": {
      "points": [
        {"name": "speed", "function": "holding", "address": 0, "datatype": "uint16", "domain": "production"},
        {"name": "state", "function": "holding", "address": 1, "datatype": "uint16", "domain": "production"}
      ]
    }
  }
}
```

## Operations

### connect(config)

Validates gateway settings, chooses the delegated protocol implementation, and connects to:

- `OPCUAConnector` when `gateway_protocol=opcua`
- `ModbusTCPConnector` when `gateway_protocol=modbus_tcp`

### test()

Returns a normalized Trim payload and adds metadata that makes the access mode explicit:

- `access_path = gateway_northbound`
- `profinet_access = indirect`
- `native_profinet = false`

### read(query)

Delegates to the selected northbound protocol.

Examples:

#### OPC UA read by node

```json
{
  "node_id": "ns=2;s=Line1.Speed"
}
```

#### OPC UA read by profile

```json
{
  "profile": "line_1"
}
```

#### Modbus TCP read

```json
{
  "function": "holding",
  "address": 0,
  "count": 2,
  "datatype": "uint16"
}
```

### discover()

- For OPC UA: delegates to OPC UA discovery/browse behavior
- For Modbus TCP: returns register-oriented discovery templates from the Modbus connector
- Adds a synthetic `profiles` discovery item when config contains reusable profiles

## Error handling and retries

This connector inherits the robustness of the delegated northbound connector:

- structured config errors
- retry behavior on transient failures
- redacted logging for secrets
- explicit partial/error payloads

## What is intentionally out of scope

The following is **not claimed** by this connector:

1. universal native PROFINET IO communication from Python
2. direct parsing of arbitrary PROFINET frames
3. automatic import of arbitrary GSDML device models into this runtime
4. device-specific semantic mapping without the gateway's exported model/register map

## Local maturity statement

Locally, this connector is mature for:

- configuration validation
- protocol selection
- gateway delegation
- dry-run behavior
- test/read/discover normalization
- unit-test coverage

Real-world completion still depends on:

- a reachable physical/virtual gateway
- actual exported OPC UA nodes or Modbus register maps
- real credentials/certificates where needed
- actual PROFINET-side devices and process image mapping

# profibus_gateway

Gateway-based PROFIBUS connector for this repo.

## Honest scope

This implementation covers **indirect access to PROFIBUS data through a gateway northbound interface**. It does **not** claim native universal PROFIBUS DP support.

Supported northbound options:

- `gateway_protocol=opcua` (recommended)
- `gateway_protocol=modbus_tcp`

## Why this exists

A generic Python-native PROFIBUS stack with meaningful discovery/read semantics across arbitrary devices is not a realistic claim for this repo today. A gateway northbound path is much more defensible and matches how many brownfield plants actually expose PROFIBUS data upstream.

## Minimal examples

### OPC UA

```json
{
  "host": "192.168.10.50",
  "gateway_protocol": "opcua",
  "port": 4840,
  "dry_run": true
}
```

### Modbus TCP

```json
{
  "host": "192.168.10.60",
  "gateway_protocol": "modbus_tcp",
  "port": 502,
  "unit": 1,
  "dry_run": true
}
```

## Notes

Use real gateway-exported node IDs, tag names, or register maps in production. Those artifacts are environment-specific and cannot be invented locally.

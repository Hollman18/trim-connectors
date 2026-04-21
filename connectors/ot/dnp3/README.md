# dnp3

- Category: ot
- Status: implemented-locally
- Auth: ip_port
- Recommended library: pydnp3 (opendnp3 bindings)

## Purpose
Provide a Python-first DNP3 master connector for this repo that is fully implemented locally around:
- transport-aware config validation
- point request normalization
- structured `connect` / `test` / `read` / `discover`
- retries / reconnect behavior
- dry-run execution
- reusable profiles for known point maps

## Covered target
This connector is for **reading known DNP3 points from an outstation**.

It is realistic for:
- DNP3 over TCP (`host`/`port`)
- DNP3 over serial (`serial_port`/line settings)
- point reads where the point map is already known
- unit tests and local hardening without requiring real field hardware

## Not covered
- generic automatic browse of unknown points
- writes / operate commands
- secure authentication configuration
- unsolicited/event orchestration
- full opendnp3 runtime management inside this repo

## Minimal config
```json
{
  "host": "192.168.1.50"
}
```

## Serial config
```json
{
  "transport": "serial",
  "serial_port": "/dev/ttyUSB0",
  "baudrate": 9600,
  "data_bits": 8,
  "stop_bits": 1,
  "parity": "N"
}
```

## Read example
```json
{
  "point_type": "analog_input",
  "index": 5,
  "variation": 1,
  "name": "line_voltage",
  "engineering_unit": "V"
}
```

## Profile example
```json
{
  "host": "192.168.1.50",
  "profiles": {
    "feeder_a": {
      "domain": "energy",
      "points": [
        {
          "point_type": "binary_input",
          "index": 0,
          "name": "breaker_closed"
        },
        {
          "point_type": "analog_input",
          "index": 1,
          "name": "kw",
          "engineering_unit": "kW"
        }
      ]
    }
  }
}
```

## Dependency note
Local tests use fake clients. Real runtime still depends on installing and validating opendnp3 Python bindings against a real DNP3 outstation.

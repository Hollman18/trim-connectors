# modbus_rtu

- Category: ot
- Runtime: python
- Auth: linked
- Recommended library/SDK: pymodbus
- License status: approved
- Status: implemented-v2-hardened

## Purpose
Industrial connector for **Modbus RTU** devices over serial/RS-485.

This connector is designed to be locally complete without pretending to solve the parts that only a real plant can validate. It implements connection setup, dry-run mode, structured read/test/discover, typed decoding, grouped point reads, profiles, retries and logging.

## Runtime decision
The runtime is **Python + pymodbus**.

Why this path was chosen:
- the repo already uses Python for OT connectors
- `pymodbus` is already the chosen dependency family for OT in this repo
- it keeps `modbus_rtu` aligned with `modbus_tcp` so read semantics and decode logic stay consistent
- it is more realistic for RS-485/serial work here than inventing a separate runtime or fragmenting the implementation across libraries

## Realistic integration path chosen
Primary path:
- **direct serial RTU** via a local device path like `/dev/ttyUSB0`, `/dev/ttyS0`, `/dev/ttyAMA0`, or `COM3`
- typical physical layer is **USB-RS485**, onboard UART + RS-485 transceiver, or an industrial serial adapter

Acceptable environment variant:
- a **TCP-to-serial / serial device server / RTU gateway** can still be used if the runtime exposes it as a serial endpoint or serial URL supported by the underlying serial stack

Not chosen as the primary model:
- pretending Modbus RTU is just Modbus TCP with another host/port shape
- pretending register discovery is automatic
- overpromising live validation without a real bus/device

## Minimal configuration
```json
{
  "port": "/dev/ttyUSB0",
  "unit": 1,
  "baudrate": 9600,
  "bytesize": 8,
  "parity": "N",
  "stopbits": 1,
  "timeout_seconds": 10,
  "address_base": "zero"
}
```

## Supported config fields
### Transport
- `port`: serial endpoint, required
- `unit`: Modbus slave/unit id, default `1`
- `baudrate`: default `9600`
- `bytesize`: `5|6|7|8`, default `8`
- `parity`: `N|E|O|M|S`, default `N`
- `stopbits`: `1|2`, default `1`
- `timeout_seconds`: connect/read timeout
- `strict`: optional serial client strict mode, default `true`
- `reconnect_on_timeout`: reconnect on transient serial errors, default `true`
- `max_retries`: retry budget for connect/reconnect behavior

### Decode defaults
- `address_base`: `zero` or `one`
- `byte_order`: `big` or `little`
- `word_order`: `big` or `little`

### Read organization
- `profiles`: named point lists with defaults for repeatable reads
- `vendor`: optional metadata only
- `source_type`: optional metadata, default `serial_rtu`
- `dry_run`: simulate successful behavior without a live device

## Read modes
### Single read
```json
{
  "function": "holding",
  "address": 0,
  "datatype": "uint16"
}
```

### Typed read with scaling
```json
{
  "function": "holding",
  "address": 100,
  "datatype": "float32",
  "byte_order": "little",
  "word_order": "little",
  "scale": 0.1,
  "engineering_unit": "bar"
}
```

### Points mode
```json
{
  "points": [
    {"name": "speed", "function": "holding", "address": 10, "datatype": "uint16", "engineering_unit": "rpm"},
    {"name": "temp", "function": "holding", "address": 11, "datatype": "int16", "scale": 0.1, "engineering_unit": "C"},
    {"name": "run_fb", "function": "coil", "address": 0, "datatype": "bool"}
  ]
}
```

### Profile mode
```json
{
  "profile": "line_a"
}
```

## Supported functions
- `holding`
- `input`
- `coil`
- `discrete`

## Supported datatypes
Register-based:
- `uint16`
- `int16`
- `uint32`
- `int32`
- `float32`
- `uint64`
- `int64`
- `float64`
- `string` with explicit register `count`

Bit-based:
- `bool`

## Discover behavior
This connector returns a **capability/discovery summary**, not magical asset browsing.

It can tell you:
- supported functions
- decode features
- configured profiles
- transport expectations
- practical limitations

It cannot infer from thin air:
- real slave IDs on your line
- real register maps
- real vendor semantics
- the correct serial parameters if you do not know them

## Honest limitations
Expected real-world dependencies that remain outside local completion:
- real serial port or real serial gateway
- actual RS-485 wiring/bus health/termination/biasing
- real slave IDs and line settings
- real device register maps and vendor meaning

Those are the only meaningful remaining gaps once local tests pass.


## Runtime-facing metadata
Read/test/discover now surface:
- `preflight_summary` with effective serial settings, retry posture and configured profiles
- `query_trace` showing resolved wire addresses and grouped point requests
- `record_count` for friendlier downstream mapping/debugging

This is local runtime traceability only. It does **not** claim field validation of bus health, slave IDs or vendor register semantics.

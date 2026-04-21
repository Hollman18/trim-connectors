# modbus_rtu

- Category: ot
- Status: implemented-v2-hardened
- Auth: linked
- Recommended library: pymodbus

## What this connector does
`modbus_rtu` implements a serious local Modbus RTU connector for serial/RS-485 environments.

It supports:
- connect
- test
- read
- discover
- dry-run mode
- typed decoding
- grouped point reads
- named profiles
- retries/reconnect on transient serial failures
- structured logging and errors
- numeric bitmask/flag extraction

## Chosen integration path
Primary path for this repo:
- direct **serial RTU** on a port like `/dev/ttyUSB0`, `/dev/ttyS0`, `/dev/ttyAMA0`, or `COM3`
- common hardware path is **USB-RS485** or another RS-485 serial adapter

Possible but environment-dependent variant:
- serial device server / TCP-serial gateway exposed as a serial endpoint or serial URL by the runtime stack

## Minimal config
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

## Example profile config
```json
{
  "port": "/dev/ttyUSB0",
  "unit": 5,
  "baudrate": 19200,
  "parity": "E",
  "profiles": {
    "line_a": {
      "domain": "production",
      "points": [
        {"name": "count_ok", "function": "holding", "address": 30, "datatype": "uint16"},
        {"name": "count_ng", "function": "holding", "address": 31, "datatype": "uint16"},
        {"name": "status_word", "function": "holding", "address": 32, "datatype": "uint16", "flags": {"run": 1, "fault": 2, "ready": 8}}
      ]
    }
  }
}
```

## Example read queries
Single register:
```json
{"function": "holding", "address": 0, "datatype": "uint16"}
```

Scaled float:
```json
{"function": "holding", "address": 100, "datatype": "float32", "byte_order": "little", "word_order": "little", "scale": 0.1, "engineering_unit": "bar"}
```

Points mode:
```json
{
  "points": [
    {"name": "speed", "function": "holding", "address": 10, "datatype": "uint16", "engineering_unit": "rpm"},
    {"name": "temp", "function": "holding", "address": 11, "datatype": "int16", "scale": 0.1, "engineering_unit": "C"}
  ]
}
```

## Important note
This connector is locally complete, but Modbus RTU is still only as good as the real environment. A passing local implementation does **not** replace:
- the real serial bus
- the correct serial settings
- the correct slave IDs
- the actual vendor register map

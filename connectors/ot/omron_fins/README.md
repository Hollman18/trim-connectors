# omron_fins

- Category: ot
- Status: implemented-v2-hardened
- Auth: ip_port
- Recommended library: fins
- Runtime: python

## Purpose
Robust local Omron FINS connector for known PLC memory reads over FINS/UDP and FINS/TCP.

## Why `fins`
For this repo, the most defendible path is a Python connector using the `fins` package because it is focused on Omron FINS semantics and can support both UDP and TCP-style connection classes without forcing a custom protocol implementation from scratch.

This connector intentionally does **not** claim generic symbolic tag browsing. FINS is realistic here as a memory-address protocol connector, not as a vendor engineering-project browser.

## Capabilities
- connect
- test
- read known FINS memory areas
- dry-run mode
- typed decoding: `bool`, `uint16`, `int16`, `uint32`, `int32`, `float32`, `string`, `bytes`
- `points` reads
- config `profiles`
- UDP and TCP transport selection
- reconnect path after transient read failures
- honest `discover()` output about scope and limitations

## Minimal config
```json
{
  "host": "192.168.1.50"
}
```

## Recommended config example
```json
{
  "host": "192.168.1.50",
  "transport": "udp",
  "port": 9600,
  "destination_network": 0,
  "destination_node": 10,
  "destination_unit": 0,
  "source_network": 0,
  "source_node": 25,
  "source_unit": 0,
  "timeout_seconds": 5,
  "max_retries": 2,
  "byte_order": "big",
  "vendor": "omron",
  "source_type": "plc",
  "profiles": {
    "line_1": {
      "domain": "production",
      "points": [
        {"name": "parts_ok", "address": "DM100", "datatype": "uint16"},
        {"name": "cycle_time", "address": "DM110", "datatype": "float32", "engineering_unit": "s"},
        {"name": "machine_run", "address": "CIO0.01", "datatype": "bool"}
      ]
    }
  }
}
```

## Supported address styles
- `DM100`
- `D100`
- `DM100.3`
- `CIO0`
- `CIO0.01`
- `WR10`
- `HR20`
- `AR50`
- `EM0:100`
- explicit form with `area`, `word`, optional `bit`, and optional `bank` for `em`

## Read examples
### Single word
```json
{
  "address": "DM100",
  "datatype": "uint16"
}
```

### Float32
```json
{
  "address": "DM110",
  "datatype": "float32",
  "engineering_unit": "bar",
  "scale": 0.1
}
```

### Bit value
```json
{
  "address": "CIO0.01",
  "datatype": "bool"
}
```

### Fixed-length string
```json
{
  "address": "DM200",
  "datatype": "string",
  "count": 8,
  "string_encoding": "ascii"
}
```

### Points mode
```json
{
  "points": [
    {"name": "run", "address": "CIO0.01", "datatype": "bool"},
    {"name": "temp", "address": "DM110", "datatype": "float32", "engineering_unit": "°C"},
    {"name": "count_ok", "address": "DM100", "datatype": "uint16"}
  ]
}
```

### Profile mode
```json
{
  "profile": "line_1"
}
```

## What this connector covers
- known Omron FINS memory-area reads
- word-based numeric decoding
- bit reads for known addresses
- repeated curated reads via profiles
- transport selection between UDP and TCP

## What this connector does not claim
- symbolic tag browsing from CX-Programmer/Sysmac projects
- automatic plant-wide discovery of variables
- write support
- guaranteed EM-bank compatibility across every Omron family without validation
- proof against a real PLC inside this repo

## Practical limitation
Live success still depends on:
- reachable PLC or gateway
- correct destination/source node settings
- real memory map
- real network path and firewall allowance
- actual Omron model behavior

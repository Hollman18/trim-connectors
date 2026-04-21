# modbus_tcp

- Category: ot
- Status: implemented-v2-hardened
- Auth: ip_port
- Recommended library: pymodbus
- Runtime: python

## Purpose
Robust Modbus TCP connector for PLCs, meters, gateways and industrial devices exposing Modbus over TCP.

## Why `pymodbus` is still the right library here
After review, `pymodbus` remains the best fit for this repository's Python runtime because it provides:
- active releases and current Python support
- native TCP client support plus simulator/server tooling useful for testing
- broad protocol coverage instead of a narrow single-device abstraction
- good alignment with industrial use cases involving TCP gateways and mixed unit IDs

Caveat: `pymodbus` changes APIs across minor/major lines and its synchronous client is not thread-safe. This connector now handles the first issue by supporting common request parameter variants and the second by serializing client access with a lock.

## Capabilities
- connect
- test
- read holding registers
- read input registers
- read coils
- read discrete inputs
- decode useful register types: `uint16`, `int16`, `uint32`, `int32`, `float32`, `uint64`, `int64`, `float64`, `string`, `bool`
- `byte_order` and `word_order` control for multi-register values
- point-based reads via inline `points`
- profile-based reads via config `profiles`
- scale / offset / engineering unit metadata
- bitmask checks and named flag decoding for numeric register values
- enriched output with `raw`, `decoded`, and `quality`
- discover common register families
- dry-run mode
- structured protocol errors
- reconnect-once path for stale/broken sockets

## Minimal config
```json
{
  "host": "192.168.1.100",
  "port": 502,
  "unit": 1
}
```

## Hardened config example
```json
{
  "host": "192.168.1.100",
  "port": 502,
  "unit": 1,
  "vendor": "schneider",
  "source_type": "plc",
  "timeout_seconds": 5,
  "max_retries": 2,
  "address_base": "zero",
  "byte_order": "big",
  "word_order": "big",
  "dry_run": false,
  "profiles": {
    "line_1": {
      "unit": 1,
      "domain": "production",
      "points": [
        {"name": "parts_ok", "function": "holding", "address": 100, "datatype": "uint16"},
        {"name": "cycle_time", "function": "holding", "address": 110, "datatype": "float32", "engineering_unit": "s"},
        {
          "name": "status_word",
          "function": "holding",
          "address": 120,
          "datatype": "uint16",
          "bitmask": 2,
          "flags": [
            {"name": "run", "bit": 0},
            {"name": "fault", "bit": 1},
            {"name": "ready", "bit": 3}
          ]
        }
      ]
    }
  }
}
```

## Single read examples
### Raw holding block
```json
{
  "function": "holding",
  "address": 0,
  "count": 10,
  "unit": 1
}
```

### Decoded float32 with engineering scaling
```json
{
  "function": "holding",
  "address": 200,
  "datatype": "float32",
  "byte_order": "little",
  "word_order": "little",
  "scale": 0.1,
  "offset": 0,
  "engineering_unit": "bar",
  "unit": 1,
  "domain": "quality"
}
```

### 64-bit counter / totalizer
```json
{
  "function": "input",
  "address": 300,
  "datatype": "uint64",
  "unit": 1,
  "domain": "energy"
}
```

### Fixed-length string
```json
{
  "function": "holding",
  "address": 500,
  "datatype": "string",
  "count": 8,
  "string_encoding": "ascii",
  "string_strip": true,
  "unit": 1
}
```

### One-based addressing example
```json
{
  "function": "holding",
  "address": 40001,
  "datatype": "uint32",
  "unit": 1,
  "address_base": "one"
}
```

## Points mode example
```json
{
  "points": [
    {"name": "speed", "function": "holding", "address": 10, "datatype": "uint16", "engineering_unit": "rpm", "domain": "production"},
    {"name": "temperature", "function": "holding", "address": 12, "datatype": "float32", "engineering_unit": "°C", "domain": "quality"},
    {
      "name": "status_word",
      "function": "holding",
      "address": 20,
      "datatype": "uint16",
      "bitmask": 2,
      "flags": {"run": 1, "fault": 2, "ready": 8}
    },
    {"name": "recipe_name", "function": "holding", "address": 40, "datatype": "string", "count": 6},
    {"name": "run_feedback", "function": "coil", "address": 0, "datatype": "bool"}
  ]
}
```

## Profile mode example
```json
{
  "profile": "line_1"
}
```

## Industrial hardening notes
- Register reads are limited to 125 per request, matching normal Modbus register limits.
- Coil/discrete reads are allowed up to 2000, matching Modbus bit-read limits.
- Unit ID is validated in range 0-255 because TCP gateways commonly bridge to serial sub-devices.
- Reads are serialized because the synchronous `pymodbus` client is not thread-safe.
- `address_base` supports zero-based and one-based operator input, reducing common register-offset mistakes during commissioning.
- Multi-register decoding supports explicit `byte_order` and `word_order` to avoid common vendor-map mistakes.
- 64-bit numbers and `float64` are supported for devices that expose totals, energy counters or precision values across 4 registers.
- `string` decoding is supported for fixed-length register windows and requires explicit `count` because vendor maps vary.
- Point reads are grouped into contiguous block reads when possible, reducing request count without hiding raw register context.
- Numeric decoded records can expose `bitmask`, `masked_value`, `mask_match`, `flags` and `active_flags` to interpret status words without forcing external parsing.
- A failed live read triggers one reconnect path before the read is retried, helping with broken idle sockets.
- Coil/discrete responses are trimmed to the requested count because some libraries/devices pad bit arrays.
- Discover output is intentionally hint-based only; Modbus cannot truly browse a map without vendor docs.

## Return schema notes
The connector still returns the shared schema from `core/`. Enriched records can include:
- `name`
- `address`
- `wire_address`
- `value`
- `raw`
- `decoded`
- `quality`
- `unit` (Modbus unit id)
- `function`
- `datatype`
- `scale`
- `offset`
- `engineering_unit`
- `byte_order`
- `word_order`
- `string_encoding`
- `bitmask`
- `masked_value`
- `mask_match`
- `flags`
- `active_flags`

Useful metadata can include:
- `count`
- `function`
- `unit`
- `address_base`
- `wire_address`
- `datatype`
- `byte_order`
- `word_order`
- `scale`
- `offset`
- `string_encoding`
- `string_strip`
- `bitmask`
- `flags`
- `attempts`
- `retried`
- `response_type` / `response_types`
- `record_mode`
- `read_mode`
- `point_count`
- `grouped_requests`
- `profile`

## Recommended production usage
- poll validated contiguous blocks or curated point lists, not one-register-at-a-time loops
- keep one client per target device and serialize calls
- tune `timeout_seconds` to device reality, not LAN optimism
- validate byte/word order against the real vendor map before trusting decoded floats, 64-bit counters or strings
- use profiles per asset/vendor/model when maps differ significantly
- preserve the vendor register map externally; this connector reads from a known map, it does not discover one
- treat bitmask/flag definitions as part of the approved vendor map, not tribal knowledge

## Current limitations
- no writes yet
- no sub-bit reads inside a single coil/discrete block because Modbus bits are already exposed as individual bit reads there
- no packed BCD/vendor-proprietary encodings
- string handling is fixed-length register decoding only; no universal charset/device-specific conventions beyond basic encodings
- profile validation is structural, not tied to a vendor catalog in-repo
- no live integration evidence against a real plant device in this repo

## Maturity call
`implemented-v2-hardened` is the honest local maturity level now: strong guardrails, broader decoding, grouped reads and solid local tests, but still below lab-tested/production-proven because there is no simulator evidence or real device evidence in-repo.

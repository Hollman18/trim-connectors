# dnp3

- Category: ot
- Status: implemented-locally
- Auth: ip_port
- Recommended library: pydnp3 (opendnp3 bindings)

## Scope
This connector now targets the most defensible **local** DNP3 shape for this repo:
- **master-side** reads
- **TCP or serial** transport selection
- reading **known points** by `point_type/index` or `group/index`
- profiles for repeatable point maps
- dry-run previews
- structured validation
- bounded retries / reconnect behavior
- honest discover output

## What it covers
- `connect`
- `test`
- `read`
- `discover`
- dry-run mode for local execution
- profiles containing reusable point lists
- retry/backoff plumbing
- transport-aware config validation
- partial read reporting when some points fail

## What it does **not** claim
- automatic discovery of an unknown DNP3 point database
- control operations / writes / CROB / setpoints
- secure authentication setup
- unsolicited/event subscription orchestration
- file transfer or full DNP3 service coverage
- automatic semantic modeling of vendor-specific points

That boundary is intentional: DNP3 is usually practical only when the outstation map is already known.

## Runtime decision
The original stub pointed toward a native/C++ bridge. For this repo, that was not the best local choice.

The chosen runtime is **Python** with an adapter boundary for optional **opendnp3 Python bindings** (`pydnp3`-style runtime) because:
- the repo’s implemented connectors are Python-first
- local testability matters more here than starting a new native bridge
- DNP3 point-map logic, config validation, retry behavior and schema shaping can all be implemented and tested locally in Python
- the remaining real-world debt becomes the expected one: a real outstation / transport / point map / security setup

## Minimal TCP config
```json
{
  "host": "192.168.1.50"
}
```

## More realistic TCP config
```json
{
  "host": "192.168.1.50",
  "port": 20000,
  "master_address": 1,
  "outstation_address": 1024,
  "timeout_seconds": 10,
  "read_timeout_seconds": 8,
  "max_retries": 2,
  "integrity_poll_on_connect": false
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
  "parity": "N",
  "master_address": 1,
  "outstation_address": 1024
}
```

## Read examples
### Single analog input by point type
```json
{
  "point_type": "analog_input",
  "index": 5,
  "variation": 1,
  "name": "line_voltage",
  "engineering_unit": "V",
  "domain": "energy"
}
```

### Single point by object group
```json
{
  "group": 20,
  "index": 3,
  "name": "pulse_count"
}
```

### Multi-point read
```json
{
  "points": [
    {
      "point_type": "binary_input",
      "index": 0,
      "name": "breaker_closed"
    },
    {
      "point_type": "analog_input",
      "index": 1,
      "variation": 1,
      "name": "feeder_kw",
      "scale": 1.0,
      "offset": 0.0,
      "engineering_unit": "kW"
    }
  ]
}
```

### Profile-based read
```json
{
  "profile": "feeder_a"
}
```

With connector config:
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
          "name": "voltage_ll",
          "engineering_unit": "V"
        }
      ]
    }
  }
}
```

## Supported point types
The connector normalizes these common DNP3 read shapes:
- `binary_input` → group 1
- `double_bit_binary_input` → group 3
- `binary_output_status` → group 10
- `counter` → group 20
- `frozen_counter` → group 21
- `analog_input` → group 30
- `analog_output_status` → group 40
- `octet_string` → group 110

You can also pass a raw `group` if your integration uses a known object group outside the aliases above.

## Discover behavior
`discover()` is intentionally honest.

It returns:
- scope notes
- transport/config summary
- session semantics / addressing guidance
- preflight summary metadata
- supported point types
- known profiles
- dry-run preview records when applicable

It does **not** pretend to browse a full unknown DNP3 database, because generic DNP3 deployments usually require an agreed point map from the vendor, utility, RTU, relay, or SCADA team.

## Dependency note
Live runtime behavior is isolated behind a small adapter. Local tests do **not** require a DNP3 stack.

For real connectivity you still need:
- validated **opendnp3 Python bindings** in the target runtime
- a reachable outstation
- real TCP/serial connectivity
- the correct link/master/outstation addresses
- the real point index map and any security requirements

## Real-world limitations that remain by design
Only these items should remain after local implementation:
- real outstation availability
- real network or serial transport access
- real point indexes / variations / classes
- real security / credential / topology validation

That is the correct remaining debt for DNP3 in this repo.

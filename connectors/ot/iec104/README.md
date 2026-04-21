# iec104

- Category: ot
- Status: implemented-locally-hardened
- Auth: ip_port
- Recommended library: `c104` (Fraunhofer `iec104-python`, built on lib60870-C)

## Purpose
Provide a Python-first IEC 60870-5-104 client connector for this repo that is fully implemented locally around:
- robust config validation
- structured `connect` / `test` / `read` / `discover`
- retries / reconnect behaviour
- dry-run execution
- reusable profiles for known IOA maps
- honest capability boundaries

## Why this approach
For IEC 104 in this repo, the realistic and defensible scope is **client-side polling/reading of already-known points**.

That means:
- connect to a remote RTU/telecontrol endpoint over TCP/2404
- target one known `common_address`
- read one or more known `io_address` values
- bind each point to a known IEC 104 ASDU type
- optionally trigger interrogation / counter interrogation for health or refresh intent

This is the most realistic path that can be implemented locally without real field hardware.

## Runtime choice
Chosen runtime: **Python**  
Chosen library: **`c104`**

Reasoning:
- actively documented Python API for IEC 104 client/server simulation and interaction
- built on top of `lib60870-C`, which is a real IEC 104 stack
- fits this repo’s Python-first strategy better than introducing a native bridge immediately
- supports the client objects we need conceptually: `Client`, `Connection`, `Station`, `Point`

## Covered target
This connector is for **reading known IEC 104 telemetry points from a remote endpoint**.

Covered locally:
- TCP IEC 104 client config (`host`, `port`)
- known `common_address`
- known `io_address` + `asdu_type` reads
- dry-run records for local development
- point profiles for repeatable maps
- retries and reconnect on transient failures
- structured errors and partial results
- capability discovery that stays honest

## Not covered
Not claimed here:
- generic automatic browse/discovery of unknown IOAs
- write/control commands
- balanced-mode edge cases or advanced topology claims
- TLS/transport security rollout inside this repo
- field validation against a real RTU/IED/SCADA gateway
- proving vendor-specific ASDU semantics without a real endpoint

## Minimal config
```json
{
  "host": "192.168.1.50"
}
```

## Recommended explicit config
```json
{
  "host": "192.168.1.50",
  "port": 2404,
  "common_address": 1,
  "init_mode": "interrogation",
  "tick_rate_ms": 100,
  "command_timeout_ms": 5000,
  "read_timeout_seconds": 5,
  "max_retries": 2
}
```

## Single read example
```json
{
  "io_address": 11,
  "asdu_type": "M_ME_NC_1",
  "name": "line_voltage",
  "engineering_unit": "V"
}
```

## Multi-point read example
```json
{
  "requests": [
    {
      "io_address": 11,
      "asdu_type": "M_SP_NA_1",
      "name": "breaker_closed"
    },
    {
      "io_address": 12,
      "asdu_type": "M_ME_NC_1",
      "name": "power_kw",
      "engineering_unit": "kW",
      "scale": 1.0,
      "offset": 0.0
    }
  ]
}
```

## Profile example
```json
{
  "host": "192.168.1.50",
  "common_address": 47,
  "profiles": {
    "feeder_a": {
      "domain": "energy",
      "points": [
        {
          "io_address": 11,
          "asdu_type": "M_SP_NA_1",
          "name": "breaker_closed"
        },
        {
          "io_address": 12,
          "asdu_type": "M_ME_NC_1",
          "name": "line_voltage",
          "engineering_unit": "V"
        },
        {
          "io_address": 13,
          "asdu_type": "M_IT_NA_1",
          "name": "energy_counter"
        }
      ]
    }
  }
}
```

## Supported ASDU types in this repo revision
Monitoring/read-oriented types covered in the local connector surface:
- `M_SP_NA_1`
- `M_DP_NA_1`
- `M_ST_NA_1`
- `M_BO_NA_1`
- `M_ME_NA_1`
- `M_ME_NB_1`
- `M_ME_NC_1`
- `M_IT_NA_1`
- `M_SP_TB_1`
- `M_DP_TB_1`
- `M_ST_TB_1`
- `M_BO_TB_1`
- `M_ME_TD_1`
- `M_ME_TE_1`
- `M_ME_TF_1`
- `M_IT_TB_1`

The connector also accepts practical aliases like `single_point`, `double_point`, `float`, `counter`, etc., and normalizes them to the canonical IEC names above.

## Honest discover() behaviour
`discover()` does **not** pretend to enumerate unknown live IOAs.

Instead it returns:
- capability notes
- current connection/config context
- supported ASDU types
- profile visibility
- explicit limitations

That is deliberate: IEC 104 does not expose a universal browse tree comparable to OPC UA.

## Dependency note
Local tests use fake clients only.

Real runtime still depends on installing and validating the `c104` package against a real IEC 104 endpoint.

## Expected real-world validation still needed
Only these items remain pending after the local implementation:
- a reachable RTU/server
- real network path and timing
- validated `common_address`
- validated `io_address` + ASDU map
- security/TLS configuration if required by deployment
- field interoperability evidence

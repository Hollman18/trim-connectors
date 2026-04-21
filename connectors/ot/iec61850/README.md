# iec61850

- Category: ot
- Status: implemented-locally-hardened
- Runtime: python
- Auth: ip/port to IEC 61850 MMS server, optional TLS transport selection metadata
- Recommended library: `pyiec61850` (Python bindings for `libiec61850`)

## Summary
This connector implements a **realistic IEC 61850 northbound client path** for this repo:
- live connectivity is modeled as **MMS client access** to an IED / IEC 61850 server
- the Python runtime uses **`pyiec61850`**, which wraps the real **`libiec61850`** stack
- offline **SCL / ICD / CID / SCD** parsing is included to make `discover`, alias resolution and local testing useful even without a plant device

## Why this runtime
For this repo, Python is the most pragmatic choice because:
- the connector framework is Python-first
- unit-testability is much better than a repo-local C++ one-off bridge
- `pyiec61850` already maps to the real `libiec61850` client library instead of inventing a fake protocol layer

That means the connector stays consistent with the repo while still using a realistic IEC 61850 client stack.

## Covered scope
Covered locally:
- `connect` to an IEC 61850 MMS endpoint
- `test` with device/server directory preview
- `read` by object reference plus Functional Constraint (`fc`)
- profile-based reads
- dataset expansion when the dataset is known from SCL/model metadata
- `discover` from:
  - live logical device / logical node / data object browsing when available
  - offline SCL/ICD/CID/SCD parsing
  - optional CSV/JSON object catalogs
- dry-run mode
- retry/backoff, reconnect on transient read failures, structured errors and redacted logging

Explicitly not covered:
- GOOSE publish/subscribe
- Sampled Values capture/subscription
- report subscription streaming
- control / write operations
- device-specific protection semantics beyond generic object references

## Minimal config
Live MMS session:
```json
{
  "host": "192.168.10.40",
  "port": 102
}
```

Dry run with offline model:
```json
{
  "dry_run": true,
  "model_path": "/data/models/protection_relay.icd",
  "ied_name": "RELAY_A"
}
```

Live plus offline model-assisted alias resolution:
```json
{
  "host": "192.168.10.40",
  "port": 102,
  "model_path": "/data/models/protection_relay.icd",
  "ied_name": "RELAY_A",
  "profiles": {
    "measurements": {
      "object_references": [
        "RELAY_ALD0/MMXU1.TotW.mag.f",
        "RELAY_ALD0/MMXU1.Hz.mag.f"
      ],
      "fc": "MX",
      "domain": "energy"
    }
  }
}
```

Optional CSV/JSON catalog:
```json
{
  "host": "192.168.10.40",
  "object_catalog_path": "/data/catalogs/iec61850-points.csv"
}
```

## Read examples
Single explicit object reference:
```json
{
  "object_reference": "RELAY_ALD0/MMXU1.TotW.mag.f",
  "fc": "MX"
}
```

Multiple references:
```json
{
  "object_references": [
    "RELAY_ALD0/MMXU1.TotW.mag.f",
    "RELAY_ALD0/LLN0.Mod.stVal"
  ]
}
```

Alias/tag resolved from model/catalog:
```json
{
  "tag": "TotW.mag.f",
  "fc": "MX"
}
```

Dataset expansion from model metadata:
```json
{
  "dataset": "Measurements"
}
```

Profile:
```json
{
  "profile": "measurements"
}
```

## Discover semantics
`discover()` returns a mix of:
- scope notes
- model summary from SCL when provided
- object catalog preview
- dataset preview
- live browse preview from logical devices / logical nodes / data objects when connected

## Model file support
Supported offline model files:
- `.icd`
- `.cid`
- `.scd`
- `.ssd`/generic SCL XML if it contains a usable `IED/AccessPoint/Server` structure

The offline parser is intentionally practical, not a full engineering workstation implementation.
It is used to improve discovery, alias resolution and dataset expansion locally.

## Environment-dependent remainder
The only acceptable real-world pending work after this local implementation is:
- live TCP reachability to the real IED/server
- real object references / FC combinations present in the target IED
- real vendor-specific model population and datasets
- optional real certificates/transport security if your deployment requires them
- lab/field validation against an actual relay / bay controller / protection IED / server

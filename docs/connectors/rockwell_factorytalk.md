# rockwell_factorytalk

- Category: scada
- Status: implemented-locally-hardened
- Runtime: python
- Auth: credentials
- Recommended library: requests (+ optional requests-kerberos/requests-ntlm for integrated auth)
- Covered family: Rockwell FactoryTalk Historian SE via PI Web API-compatible northbound access

## Summary
This connector does **not** claim to cover the whole FactoryTalk portfolio.
It is intentionally implemented for the **FactoryTalk Historian SE** family where a **PI Web API-compatible HTTP endpoint** is the most realistic integration surface for this repository.

That choice is deliberate:
- it is a real deployment pattern in Rockwell environments
- it is stable and mockable over HTTP/JSON
- it supports robust local implementation of `connect`, `test`, `read`, and `discover`
- it avoids pretending that Windows-only/native vendor SDKs were locally validated when they were not

## Investigated integration paths
### 1) FactoryTalk View native APIs / vendor .NET stacks
Rejected for this connector because they are much more Windows/runtime/license dependent and not realistically verifiable end-to-end in this repo without a real installation.

### 2) FactoryTalk Linx / OPC UA exposure
Realistic, but better represented either by transport-level OPC UA connectors or by a narrower View/Linx-specific connector. It is not a clean generic `rockwell_factorytalk` umbrella unless scope is made very explicit.

### 3) FactoryTalk Historian SE / PI Web API compatibility
Chosen. This is the cleanest path to high local maturity with the least fake surface area.

## Runtime decision
**Python** was chosen because the covered integration path is HTTP/JSON-first and the repo already contains a hardened PI Web API implementation pattern that can be reused safely.

## Supported operations
- `connect`
- `test`
- `read`
- `discover`
- current value reads
- recorded history reads
- PI Point / historian point path resolution
- AF Attribute path resolution
- dry-run request previews
- retry/backoff on transient failures
- structured auth/config/read error mapping
- explicit FactoryTalk scope metadata in `test()` and `discover()`
- per-record target trace metadata for read results
- partial detection when multi-target streamset responses omit a requested historian target

## Config notes
The connector accepts native PI-style fields plus FactoryTalk-friendly aliases such as:
- `historian_base_url`
- `pi_web_api_base_url`
- `factorytalk_base_url`
- `historian_host`
- `factorytalk_host`
- `historian_web_api_path`
- `factorytalk_web_api_path`

It also enforces explicit family scope through `factorytalk_family`, which currently supports:
- `historian_se`
- `historian`

Any attempt to use this connector as if it covered the whole FactoryTalk portfolio is rejected by scope validation.

## What is out of scope
- FactoryTalk View SE/ME native runtime APIs
- FactoryTalk Linx direct browsing/reads without historian/web API layer
- OPC DA/DCOM native clients
- AssetCentre / Batch / Metrics admin APIs
- writes/commands to OT systems

## Real-world dependencies still required
- reachable FactoryTalk Historian / PI Web API-compatible deployment
- valid credentials or integrated-auth environment
- real historian endpoints/tags/AF structure
- environment-specific licensing/version validation

# osi_pi_af

- Category: scada
- Status: implemented-locally-hardened
- Runtime: python
- Auth: credentials
- Recommended library: requests (+ optional requests-kerberos/requests-ntlm for integrated auth)
- Covered family: OSIsoft / AVEVA PI Asset Framework via PI Web API AF endpoints

## Summary
`osi_pi_af` is the **AF-specific** companion to the broader `osisoft_pi` connector.
It deliberately covers **PI Asset Framework access through PI Web API**, with explicit emphasis on AF paths, AF browsing, AF attribute resolution, and attribute-backed stream reads.

## Investigated integration paths
### 1) PI AF SDK / native .NET APIs
Rejected for this repo because they are OS/runtime dependent, much harder to validate locally, and would create a false sense of completeness without a real Windows/AF deployment.

### 2) Broad PI Web API connector only
Already useful and already implemented as `osisoft_pi`, but not explicit enough when the requested target is specifically AF.

### 3) PI Web API AF surface
Chosen. It is the most realistic path to high local maturity with clean HTTP mocks and a truthful scope:
- `/assetservers`
- `/assetdatabases`
- `/elements`
- `/attributes`
- `/search/query`
- `/streams/{webId}/value`
- `/streams/{webId}/recorded`
- `/streamsets/value`
- `/streamsets/recorded`

## Runtime decision
**Python** was chosen because the integration surface is HTTP/JSON-first and the repo already has a hardened PI Web API implementation pattern that can be safely reused.

## Supported operations
- `connect`
- `test`
- `read`
- `discover`
- AF server resolution
- AF database resolution
- AF element resolution
- AF attribute path resolution
- current value reads
- recorded history reads
- dry-run request previews
- retry/backoff on transient failures
- structured auth/config/read/discover error mapping

## Config notes
The connector accepts PI-style config plus AF-friendly aliases for:
- base URL / host / PI Web API path
- AF server
- AF database
- default or discovery element path

By default it **enforces AF attribute paths** for read operations.
A caller can opt into mixed point handling with `allow_pi_point_paths=true`, but that is intentionally non-default because AF is the primary contract.

## What is covered in AF
Covered locally:
- browsing AF servers via PI Web API
- browsing AF databases from a configured server
- browsing top-level elements from a configured database
- browsing attributes from a configured element path
- reading current/recorded values from AF attributes via attribute `WebId`
- resolving AF attribute paths like `\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed`
- emitting AF-scope metadata in `test()` and `discover()` so downstream runtime can trace the configured AF server/database/element assumptions
- emitting per-record target trace metadata for AF reads

## What is intentionally outside scope
- PI AF SDK / Windows-native behavior
- AF writes / create/update/delete operations
- Event Frames as a dedicated connector contract
- analytics/template authoring or admin APIs
- environment-specific SSO validation beyond HTTP-layer support

## Real-world dependencies still required
- reachable PI Web API deployment
- real AF hierarchy and content
- real credentials / Kerberos / NTLM / bearer / cookie context as applicable
- permissions to enumerate/read the target AF structures

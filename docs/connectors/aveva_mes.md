# aveva_mes

- Category: mes
- Runtime: python
- Auth: basic, bearer, pat, api_key_header, session, none
- Recommended library/SDK: requests
- License status: review
- Local maturity: implemented-locally-hardened

## Integration decision

For this repo, the most defensible implementation path is **AVEVA MES over a northbound OData/REST HTTP surface**, modeled as an **AVEVA MES OData-like** family.

Why this path:

- It is the most realistic surface that can be implemented and tested locally without access to a customer AVEVA environment.
- It matches the stronger HTTP/OData connector architecture already present in this repo.
- It is more honest than pretending support for proprietary thick-client APIs, undocumented SQL schemas or unverified SOAP stacks.
- It keeps the remaining uncertainty where it actually belongs: deployment specifics, credentials, permissions and exposed entity sets.

## What this connector covers

This implementation supports:

- `connect`
- `test`
- `read`
- `discover`
- OData service-document inspection
- `$metadata` inspection
- entity-set reads
- generic HTTP request mode for tenant-specific endpoints on the same surface
- auth via basic, bearer token, PAT-via-basic-wrapper, API-key header, session cookie or none
- dry-run previews
- profile-based query presets
- configurable connect-time preflight against service document / metadata / custom request
- `@odata.nextLink` pagination plus `$skip/$top` fallback
- partial discovery with per-root error items instead of failing the whole discover pass
- traceable request metadata (`operation`, `root`, `entity_set`, `resource_path`)
- structured error mapping
- retry/backoff handling
- sanitized logging and env-var secret resolution

## What it does **not** cover

This connector does **not** claim support for all AVEVA MES deployment modes or all historical integration mechanisms.

Out of scope:

- Windows-only proprietary SDKs or thick-client automation
- direct database coupling as the primary supported surface
- SOAP/WCF unless a real environment proves that is the exposed northbound path worth modeling here
- write/update/delete semantics
- workflow execution semantics specific to one tenant or plant

## Runtime decision

**Python + requests** was chosen instead of .NET because:

- the repo’s mature locally hardened HTTP connectors are already Python-first
- local mocking/testing is faster and more coherent in this codebase
- the target surface selected here is HTTP/OData, where .NET adds no local validation advantage
- the previous `.NET + vendor SDK` assumption was just a skeleton placeholder, not validated evidence

## Expected config shape

See `connectors/mes/aveva_mes/config.json`.

Typical fields:

- `base_url`
- `odata_base_path`
- `service_root`
- `auth_mode`
- credentials/token/cookie fields depending on auth mode
- retry/timeouts/TLS flags
- `discover_roots`
- `profiles`

## Live-environment unknowns that remain normal

These are the only expected remaining unknowns after local completion:

- exact AVEVA MES version/edition
- exact published root path and service root
- exact entity names and metadata content
- real credentials/tokens/cookies
- real permissions/roles
- reverse-proxy/TLS behavior in the customer environment

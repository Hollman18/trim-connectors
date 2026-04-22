# siemens_opcenter

- Category: mes
- Runtime: python
- Auth: basic, bearer, api_key_header, session, none
- Recommended library/SDK: requests
- License status: review
- Local maturity: implemented-locally-hardened

## Integration decision

For this repo, the most defensible implementation path is **Siemens Opcenter over a northbound OData/REST HTTP surface**, modeled as an **Opcenter Execution-like** family.

Why this path:

- It is realistic for modern enterprise/MOM integrations where an HTTP northbound API or gateway is exposed.
- It matches the architecture already used by the stronger connectors in this repo.
- It can be locally implemented and tested without pretending access to proprietary Siemens thick-client stacks.
- It keeps the remaining uncertainty where it actually belongs: customer deployment specifics, credentials, permissions and entity availability.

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
- auth via basic, bearer token, API-key header, session cookie or none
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

This connector does **not** claim support for all Siemens Opcenter products or all Siemens APIs.

Out of scope:

- SOAP/WCF or legacy proprietary service stacks
- desktop/thick-client automation
- APS / finite scheduling APIs
- Intelligence, RD&L or other product-specific non-OData surfaces
- write/update/delete semantics
- tenant-specific workflows, transactions or orchestration logic

## Runtime decision

**Python + requests** was chosen instead of Java because:

- the repo’s mature connectors are already Python-first
- local testing/mocking is much faster and more coherent here
- the target integration is HTTP/OData, where Java adds no local advantage
- “vendor API via Java” was only a skeleton assumption and not a validated requirement

## Expected config shape

See `connectors/mes/siemens_opcenter/config.json`.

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

- exact Opcenter deployment family/version
- exact published root path and service root
- exact entity names and metadata content
- real credentials/tokens/cookies
- real permissions/roles
- reverse-proxy/TLS behavior in the customer environment

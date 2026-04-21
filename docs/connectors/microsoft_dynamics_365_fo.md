# microsoft_dynamics_365_fo

- Category: erp
- Runtime: python
- Auth: oauth2
- Recommended library/SDK: requests + msal
- License status: approved
- Maturity: implemented locally, pending real-tenant validation only

## What was researched
This connector was implemented against the public Microsoft documentation for Dynamics 365 Finance & Operations service endpoints and OData behavior.

Key findings used in implementation:
- Finance & Operations exposes the public OData service root at `https://<environment>/data`.
- REST metadata is available at `https://<environment>/Metadata`, with `https://<environment>/Metadata/DataEntities` returning data entity metadata.
- Authentication uses Microsoft Entra ID OAuth 2.0. FO supports service-to-service client credentials for confidential clients.
- The OAuth audience/resource is the FO environment URL itself; in modern MSAL usage this maps cleanly to the scope `<resource_url>/.default`.
- The external application must also be registered inside FO under **System administration > Setup > Microsoft Entra applications** and mapped to a user/service account.
- OData supports `$filter`, `$count`, `$orderby`, `$skip`, `$top`, `$expand` (first level only), and `$select`.
- Microsoft documents server-driven paging with a maximum page size of 10,000.
- Cross-company reads require `cross-company=true`; filtering to a specific legal entity is commonly done with `dataAreaId eq '<company>'`.
- Only public data entities (`IsPublic = true`) are exposed.
- Authentication issues commonly come from wrong tenant, wrong audience, trailing slash mistakes, app registration mismatch, or missing FO-side external application registration.

## Runtime decision
**Chosen runtime:** Python

**Chosen libraries:** `requests` + `msal`

### Why
- The repo already standardizes several HTTP/OAuth connectors in Python.
- `requests` is already used and fits FO OData + metadata HTTP access well.
- `msal` is Microsoft’s appropriate client library for Entra ID token acquisition.
- There is no compelling FO-specific Python SDK advantage here; the platform is HTTP-first and OData/metadata driven.
- This keeps the connector dependency footprint small and aligned with the rest of the repository.

## Implemented capabilities

### connect
- Validates required OAuth configuration.
- Resolves config through the repo’s auth/config machinery.
- Normalizes `resource_url` and optional aliases.
- Acquires a bearer token through `msal.ConfidentialClientApplication.acquire_token_for_client()`.
- Creates a persistent `requests.Session` with `Authorization: Bearer <token>`.
- Supports `dry_run` mode without live network calls.
- Logs structured success/failure events.

### test
- Calls the FO OData service root (`/data`) to verify authenticated access.
- Returns a preview of entity sets when available.
- Supports dry-run test output.

### read
- Supports direct URL, endpoint/path, or entity-driven reads.
- Supports OData query composition for:
  - `$select`
  - `$filter`
  - `$orderby`
  - `$expand`
  - `$top`
  - `$skip`
  - `$count`
- Supports `company` helper which injects `dataAreaId` filtering and enables cross-company automatically.
- Supports explicit `cross_company` flag.
- Follows `@odata.nextLink` pagination up to a configurable page limit.
- Supports dry-run request preview.
- Returns schema-compliant payloads.

### discover
- Reads the OData service document from `/data`.
- Reads entity metadata from `/Metadata/DataEntities`.
- Returns previews for both sources.
- Gracefully degrades if one discovery source works and the other fails.

### config hardening
- Strong validation for timeouts, retries, page sizes, booleans, and URLs.
- Sensible defaults for paging, TLS verification, metadata path, service root path, and user-agent.
- Environment-secret friendly config because the repo’s config resolver is used.

### error handling / retries / logging
- Uses the repo retry wrapper for token acquisition and HTTP requests.
- Maps HTTP status classes to meaningful connector errors:
  - 401/403 -> `auth_error`
  - 429 -> `rate_limit`
  - 5xx -> transient connection errors
  - 404 / other 4xx -> permanent connection errors
- Emits structured logs for connect/read/test/discover success and failure paths.
- Redacts sensitive values in logs.

## Example configuration
```json
{
  "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
  "client_secret": "env:D365_FO_CLIENT_SECRET",
  "resource_url": "https://contoso.operations.dynamics.com",
  "timeout_seconds": 30,
  "max_retries": 3,
  "page_size": 1000,
  "max_pages": 10,
  "verify_tls": true
}
```

## Example reads

### Dry run
```python
connector.read({
  "entity": "CustomersV3",
  "select": ["CustomerAccount", "OrganizationName", "dataAreaId"],
  "company": "usmf",
  "top": 5,
  "dry_run": True
})
```

### Live entity read
```python
connector.read({
  "entity": "CustomersV3",
  "filter": "startswith(CustomerAccount, 'US')",
  "cross_company": True,
  "top": 100
})
```

### Direct endpoint read
```python
connector.read({
  "endpoint": "/data/VendorsV2?$top=20"
})
```

## Files expected to matter in real environments
- Entra tenant ID
- Entra application/client ID
- Client secret or future certificate-based credentials
- FO environment URL
- FO-side external application registration
- Permissions of the mapped service account
- Presence and publication state of target data entities

## What still depends on a real tenant
The remaining unverified items are exclusively environment-dependent:
- real tenant
- real credentials
- real permissions
- confirmation of exact entity names available in that tenant
- confirmation that the service account can access the intended entities
- confirmation of live token audience/tenant alignment in the target environment

## Practical troubleshooting notes
If a real connection fails later, the highest-probability causes are:
1. wrong `resource_url` or wrong trailing slash handling
2. wrong tenant endpoint
3. app not registered inside FO
4. missing FO permissions on the mapped service account
5. entity not public or named differently in that environment
6. environment/network restrictions or conditional access

## Maturity assessment
**Current state:** strong local implementation

**What this means:**
- connector logic is implemented
- config/model/docs/tests are implemented
- local behavior is validated through unit tests and contract tests
- the only remaining uncertainty is real environment validation

**Maturity label:** `implemented-locally / tenant-validation-pending`

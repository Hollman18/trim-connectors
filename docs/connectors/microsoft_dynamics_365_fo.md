# microsoft_dynamics_365_fo

- Category: erp
- Runtime: python
- Auth: oauth2
- Recommended library/SDK: requests + msal
- License status: approved
- Maturity: implemented locally, pending real-tenant validation only

## Runtime-facing capabilities
- `connect`, `test`, `read`, `discover`
- OAuth2 client credentials against Entra ID
- OData reads via `/data`
- REST metadata discovery via `/Metadata/DataEntities`
- helper semantics for `company` and `cross_company`
- `@odata.nextLink` pagination
- reusable `profiles`
- optional `connect_preflight`
- dry-run request previews
- structured error mapping and retry metadata

## Important semantics
### connect
- normalizes `resource_url`, scope, authority host, paging and TLS settings
- acquires an access token with `msal`
- builds a persistent `requests.Session`
- can optionally run `connect_preflight: true` to verify authenticated access to the FO service root during `connect`
- stores the last connect failure so `test()` can surface the real reason instead of a generic `not_connected`

### read
Supports:
- direct `url`, `endpoint`, `path`
- entity-driven reads such as `CustomersV3`
- OData query composition for `$select`, `$filter`, `$orderby`, `$expand`, `$top`, `$skip`, `$count`
- `company` helper which injects `dataAreaId eq '<company>'`
- `cross_company`
- `record_path`
- `max_pages`
- `profiles`
- `dry_run`

Returned metadata now includes request URL, query options used, `record_path`, cross-company state, company helper value, page traversal info, and optional profile name.

### discover
Returns:
- configured `profiles` preview when present
- OData service document summary from `/data`
- entity metadata summary from `/Metadata/DataEntities`
- partial discovery output when one side works and the other fails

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
  "connect_preflight": false,
  "profiles": {
    "customers_usmf": {
      "entity": "CustomersV3",
      "company": "usmf",
      "select": ["CustomerAccount", "OrganizationName", "dataAreaId"],
      "top": 100
    }
  }
}
```

## Example reads
### Dry run with profile
```python
connector.read({"profile": "customers_usmf", "dry_run": True})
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

## What still depends on a real tenant
Only environment validation remains:
- real tenant and app registration
- FO-side external application registration
- actual service-account permissions
- exact public entity availability in that tenant
- live conditional access / network constraints

## Honest boundary
This connector now has strong runtime semantics locally, but it still does **not** claim field-by-field business validation without a real FO environment.

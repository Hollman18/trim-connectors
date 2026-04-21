# microsoft_dynamics_365_fo

- Category: erp
- Status: implemented
- Auth: oauth2 (Microsoft Entra ID client credentials)
- Recommended library: requests + msal

## Purpose
Read data from Microsoft Dynamics 365 Finance & Operations using the public OData service root (`/data`) and the REST metadata endpoint (`/Metadata/DataEntities`).

## Supported flows
- `connect`: obtains an OAuth2 access token for the FO environment URL audience/scope.
- `test`: validates authenticated access against the OData service root.
- `read`: queries entity sets via OData with pagination support.
- `discover`: inspects the OData service document plus REST metadata entity listings.

## Minimal config
```json
{
  "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_secret": "env:D365_FO_CLIENT_SECRET",
  "resource_url": "https://contoso.operations.dynamics.com"
}
```

## Important tenant prerequisites
1. Microsoft Entra app registration exists.
2. The FO environment is registered as an external application under **System administration > Setup > Microsoft Entra applications**.
3. The mapped service account has permission to the target data entities.
4. The entities you want to read are public (`IsPublic = true`).

## Read examples
Dry run:
```python
connector.read({"entity": "CustomersV3", "top": 5, "cross_company": True, "dry_run": True})
```

Live query:
```python
connector.read({
  "entity": "CustomersV3",
  "select": ["CustomerAccount", "OrganizationName", "dataAreaId"],
  "filter": "CustomerAccount eq 'US-001'",
  "company": "usmf",
  "max_pages": 2
})
```

Direct endpoint form:
```python
connector.read({"endpoint": "/data/CustomersV3?$top=10"})
```

## Discovery notes
Discovery uses:
- `/data`
- `/Metadata/DataEntities`

The second endpoint is especially useful because it returns entity metadata without needing to parse the full OData EDMX document.

## Known platform constraints
- OData actions added through extensions are not supported by the public OData service.
- `$expand` only supports first-level expansion.
- Server-driven paging is capped by Microsoft documentation at a maximum page size of 10,000.
- Cross-company reads require `cross-company=true`, and company-specific filtering is normally done with `dataAreaId`.
- Final validation still requires a real tenant and real entity permissions.

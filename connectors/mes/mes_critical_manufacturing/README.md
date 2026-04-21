# mes_critical_manufacturing

- Category: mes
- Status: implemented-locally
- Auth: pat | bearer | client_credentials | jwt_bearer | password | basic | none
- Recommended library: requests

## Purpose
Connector for **Critical Manufacturing MES / Data Platform OData**.

## Primary scope
This implementation targets the documented **Data Platform OData v4** surface under `/datamanager/odata`, with auth handled either by:
- Personal Access Token (PAT) over Basic auth
- Pre-issued Bearer token
- Security Portal OAuth2 token acquisition

## Minimal config
```json
{
  "base_url": "https://mes.example.com",
  "auth_mode": "pat",
  "pat_token": "env:CM_PAT",
  "default_root": "CDM"
}
```

## Notes
- Best local path for this repo is OData/Data Platform, not in-process CM assemblies.
- Real datasets, roots, scopes and permissions still depend on the target CM environment.
- The connector supports service document, metadata, dataset reads and generic request mode.

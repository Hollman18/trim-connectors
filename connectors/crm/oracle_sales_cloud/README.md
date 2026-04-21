# oracle_sales_cloud

- Category: crm
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for oracle_sales_cloud.

## Minimal config
```json
{
  "connector_id": "oracle_sales_cloud",
  "auth_type": "credentials",
  "timeout_seconds": 10,
  "required_fields": [
    "host",
    "username",
    "password"
  ]
}
```

## Notes
This connector must return the common JSON schema and avoid crashes on connection failure.

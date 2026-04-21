# infor_cloudsuite_industrial

- Category: erp
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for infor_cloudsuite_industrial.

## Minimal config
```json
{
  "connector_id": "infor_cloudsuite_industrial",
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

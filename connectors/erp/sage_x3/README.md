# sage_x3

- Category: erp
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for sage_x3.

## Minimal config
```json
{
  "connector_id": "sage_x3",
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

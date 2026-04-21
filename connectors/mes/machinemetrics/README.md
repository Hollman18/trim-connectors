# machinemetrics

- Category: mes
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for machinemetrics.

## Minimal config
```json
{
  "connector_id": "machinemetrics",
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

# abb_ac500

- Category: plc
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for abb_ac500.

## Minimal config
```json
{
  "connector_id": "abb_ac500",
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

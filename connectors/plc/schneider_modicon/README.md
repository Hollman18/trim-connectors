# schneider_modicon

- Category: plc
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for schneider_modicon.

## Minimal config
```json
{
  "connector_id": "schneider_modicon",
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

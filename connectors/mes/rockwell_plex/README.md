# rockwell_plex

- Category: mes
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for rockwell_plex.

## Minimal config
```json
{
  "connector_id": "rockwell_plex",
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

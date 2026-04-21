# microsoft_teams

- Category: channels
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for microsoft_teams.

## Minimal config
```json
{
  "connector_id": "microsoft_teams",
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

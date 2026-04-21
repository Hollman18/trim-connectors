# bosch_rexroth

- Category: plc
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for bosch_rexroth.

## Minimal config
```json
{
  "connector_id": "bosch_rexroth",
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

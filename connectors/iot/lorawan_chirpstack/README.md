# lorawan_chirpstack

- Category: iot
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for lorawan_chirpstack.

## Minimal config
```json
{
  "connector_id": "lorawan_chirpstack",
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

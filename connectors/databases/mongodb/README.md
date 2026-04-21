# mongodb

- Category: databases
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for mongodb.

## Minimal config
```json
{
  "connector_id": "mongodb",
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

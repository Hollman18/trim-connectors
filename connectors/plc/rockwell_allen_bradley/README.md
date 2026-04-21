# rockwell_allen_bradley

- Category: plc
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for rockwell_allen_bradley.

## Minimal config
```json
{
  "connector_id": "rockwell_allen_bradley",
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

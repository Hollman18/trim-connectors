# rockwell_factorytalk_view

- Category: scada
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for rockwell_factorytalk_view.

## Minimal config
```json
{
  "connector_id": "rockwell_factorytalk_view",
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

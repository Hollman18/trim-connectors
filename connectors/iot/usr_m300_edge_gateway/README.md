# usr_m300_edge_gateway

- Category: iot
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for usr_m300_edge_gateway.

## Minimal config
```json
{
  "connector_id": "usr_m300_edge_gateway",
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

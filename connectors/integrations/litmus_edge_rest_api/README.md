# litmus_edge_rest_api

- Category: integrations
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for litmus_edge_rest_api.

## Minimal config
```json
{
  "connector_id": "litmus_edge_rest_api",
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

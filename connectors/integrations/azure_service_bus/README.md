# azure_service_bus

- Category: integrations
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for azure_service_bus.

## Minimal config
```json
{
  "connector_id": "azure_service_bus",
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

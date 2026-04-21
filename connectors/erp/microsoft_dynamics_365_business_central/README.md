# microsoft_dynamics_365_business_central

- Category: erp
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for microsoft_dynamics_365_business_central.

## Minimal config
```json
{
  "connector_id": "microsoft_dynamics_365_business_central",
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

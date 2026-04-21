# sap_digital_manufacturing

- Category: mes
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for sap_digital_manufacturing.

## Minimal config
```json
{
  "connector_id": "sap_digital_manufacturing",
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

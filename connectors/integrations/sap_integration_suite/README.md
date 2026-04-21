# sap_integration_suite

- Category: integrations
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for sap_integration_suite.

## Minimal config
```json
{
  "connector_id": "sap_integration_suite",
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

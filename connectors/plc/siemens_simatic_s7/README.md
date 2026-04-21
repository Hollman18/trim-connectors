# siemens_simatic_s7

- Category: plc
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for siemens_simatic_s7.

## Minimal config
```json
{
  "connector_id": "siemens_simatic_s7",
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

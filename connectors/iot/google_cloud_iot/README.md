# google_cloud_iot

- Category: iot
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for google_cloud_iot.

## Minimal config
```json
{
  "connector_id": "google_cloud_iot",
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

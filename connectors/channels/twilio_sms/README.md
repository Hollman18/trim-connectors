# twilio_sms

- Category: channels
- Status: skeleton
- Auth: credentials
- Recommended library: tbd

## Purpose
Connector scaffold for twilio_sms.

## Minimal config
```json
{
  "connector_id": "twilio_sms",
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

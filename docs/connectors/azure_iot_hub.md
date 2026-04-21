# azure_iot_hub

- Category: iot
- Runtime: python
- Auth: credentials
- Recommended library/SDK: requests
- Status: implemented-locally-hardened

## Purpose
Read-only connector for the **Azure IoT Hub service-facing REST API**.

It is designed for:
- service statistics
- device identity reads
- device twin reads
- SQL-like twin queries
- bounded discovery previews

It is **not** a device SDK replacement and does not claim MQTT/AMQP ingest or telemetry consumption support.

## Integration decision
The connector uses the official **Azure IoT Hub REST service API** over HTTPS rather than an Azure-specific Python management SDK.

Why:
- best fit for this repo's existing Python HTTP connector patterns
- easier to test locally with mocks
- keeps the implementation honest and portable
- directly covers the registry/twin/query surface that matters most for backend integrations

## Supported operations
- `connect`
- `test`
- `read`
- `discover`

### `read` modes
- `twins_query`
- `devices_list`
- `device_identity`
- `device_twin`
- `service_statistics`
- `raw_request`

## Authentication
Supported auth patterns:
- IoT Hub service-side `connection_string`
- `host` + `shared_access_key_name` + `shared_access_key`
- pre-generated `sas_token`

## Minimal configuration
```json
{
  "connection_string": "HostName=my-hub.azure-devices.net;SharedAccessKeyName=iothubowner;SharedAccessKey=BASE64KEY",
  "timeout_seconds": 30
}
```

Alternative:
```json
{
  "host": "my-hub.azure-devices.net",
  "shared_access_key_name": "iothubowner",
  "shared_access_key": "BASE64KEY"
}
```

## Example reads
### Service statistics
```python
connector.read({"mode": "service_statistics"})
```

### Device twin
```python
connector.read({
  "mode": "device_twin",
  "device_id": "line-01-sensor-004"
})
```

### Twin query
```python
connector.read({
  "mode": "twins_query",
  "query": "SELECT deviceId, connectionState, status FROM devices",
  "page_size": 100,
  "max_pages": 2
})
```

## Discovery behaviour
`discover()` returns:
- configured profiles
- connector-supported modes
- optional live service statistics
- optional query preview when explicitly enabled

## Error handling
- `401/403` → `auth_error`
- `404` → `permanent_connection_error`
- `429` → `rate_limit`
- `408/409/412/5xx` → `transient_connection_error`

## What is still environment-dependent
Only these items remain pending outside local implementation:
- real Azure IoT Hub
- real credentials / SAS policy
- real permissions
- real devices / twins / tags / reported properties

## Maturity statement
This connector is no longer a skeleton. It is locally implemented, documented and unit-tested for the Azure IoT Hub service-facing read surface. Remote validation is still required before claiming production field validation.

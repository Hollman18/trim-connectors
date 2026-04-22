# mqtt

- Category: ot
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: paho-mqtt

## Purpose
Industrial-friendly MQTT connector for connection tests and bounded subscription reads against plant, edge and cloud brokers.

## Minimal config
```json
{
  "connector_id": "mqtt",
  "auth_type": "credentials",
  "timeout_seconds": 10,
  "required_fields": [
    "host"
  ]
}
```

## Recommended config
```json
{
  "host": "broker.local",
  "port": 8883,
  "client_id": "trim-edge-reader-01",
  "username": "env:MQTT_USERNAME",
  "password": "env:MQTT_PASSWORD",
  "protocol": "3.1.1",
  "transport": "tcp",
  "tls": true,
  "ca_certs": "/etc/ssl/certs/ca-bundle.crt",
  "cert_reqs": "required",
  "connect_timeout_seconds": 8,
  "read_timeout_seconds": 5,
  "keepalive_seconds": 60,
  "reconnect_min_delay_seconds": 1,
  "reconnect_max_delay_seconds": 30,
  "max_inflight_messages": 20,
  "max_queued_messages": 0,
  "max_retries": 3
}
```

## WebSocket variant
```json
{
  "host": "broker.example.com",
  "port": 443,
  "transport": "websockets",
  "websocket_path": "/mqtt",
  "tls": true,
  "username": "env:MQTT_USERNAME",
  "password": "env:MQTT_PASSWORD"
}
```

## Read model
`read()` performs a bounded `subscribe -> collect -> unsubscribe` cycle.

Supported query fields:
- `topic` or `topics`
- `qos` (0-2)
- `max_messages` (1-1000)
- `read_timeout_seconds`
- `include_retained`
- `topic_regex`
- `topic_exclude_regex`
- `payload_contains`
- `json_required_keys`
- `json_field_equals`
- `payload_mode`: `auto`, `json`, `text`, `hex`, `base64`
- `parse_json`
- `payload_preview_bytes`

Example:
```json
{
  "topics": [
    {"topic": "factory/line1/#", "qos": 1},
    "factory/line1/state"
  ],
  "max_messages": 10,
  "read_timeout_seconds": 5,
  "include_retained": true,
  "topic_regex": "^factory/line1/(telemetry|state)",
  "payload_contains": "line1",
  "json_field_equals": {
    "device.status": "running"
  },
  "payload_mode": "auto"
}
```

## Discover / preflight
`discover()` devuelve preflight/advisory runtime-facing: modo (`offline`/`dry_run`/`live`), resumen de conexión, campos de `query` soportados y límites de lectura. No intenta enumerar un catálogo autoritativo de topics porque MQTT no lo ofrece de forma estándar.

## Hardening notes
- Validates transport, protocol, QoS, keepalive, retry windows, MQTT wildcard shape and preview limits.
- Rejects `username` without `password` to avoid anonymous fallback mistakes.
- Redacts sensitive config values in logs.
- Distinguishes connect success from SUBACK QoS reason codes so QoS 1/2 is not misclassified as failure.
- Supports optional post-subscription filtering with `topic_regex`, `topic_exclude_regex`, `payload_contains`, `json_required_keys` and `json_field_equals`.
- Reports `requested_max_messages`, `received_messages`, `filtered_out_messages` and `retained_skipped_messages` in metadata so bounded reads and dry-runs are easier to interpret consistently.
- Always attempts unsubscribe cleanup after bounded reads.
- Supports TLS and WSS options but keeps `tls_insecure` as an explicit opt-in diagnostic flag.

## Real library limitations
- Paho needs an active network loop (`loop_start()`/`loop_forever()`) to process CONNACK/SUBACK/messages.
- Paho persistent session state is only in memory; restarting the process can still lose in-flight QoS 1/2 guarantees.
- With `clean_session=True`, Paho may republish QoS>0 across reconnection, which can duplicate QoS 2 deliveries.
- Topic/payload filters are applied after the broker delivers matching subscribed topics; they reduce returned records, but they do not prevent the broker/client from receiving those messages during the bounded window.
- This connector is for bounded reads and diagnostics, not a 24/7 stream processor.

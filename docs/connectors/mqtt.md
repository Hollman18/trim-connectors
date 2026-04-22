# MQTT

## Qué es
Conector Trim para brokers MQTT orientado a entornos IoT/OT reales con lecturas acotadas por ventana de tiempo y controles más estrictos de conexión.

## Librería recomendada
- paho-mqtt

## Tipo de autenticación
- credentials
- soporta usuario/contraseña y TLS opcional
- admite resolución `env:VARIABLE` en credenciales

## Datos que puede leer
- topics IoT, edge, telemetría y eventos
- snapshots retenidos
- payloads JSON, texto UTF-8 y binarios

## Requisitos de red y permisos
- acceso de red al broker
- puertos correctos abiertos (`1883`, `8883` o websocket/WSS según despliegue)
- ACLs de lectura sobre los topics requeridos
- CA/certificados válidos si se usa TLS

## Configuración mínima
```json
{
  "host": "broker.local"
}
```

## Configuración recomendada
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
  "max_queued_messages": 0
}
```

## Variante WebSocket/WSS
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

## Modelo de lectura
`read()` hace `subscribe -> collect -> unsubscribe`.

Campos soportados en `query`:
- `topic` o `topics`
- `qos`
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

Ejemplo:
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

## Endurecimiento aplicado
- validación estricta de `transport`, `protocol`, `keepalive`, reintentos, wildcards MQTT y límites de lectura
- rechazo explícito de `username` sin `password`
- sanitización/redacción de secretos en logs
- cleanup garantizado de `unsubscribe` al terminar la ventana de lectura
- soporte de TLS y WSS con `websocket_path`
- clasificación correcta de reason codes de SUBACK para no marcar QoS 1/2 como fallo
- filtros opcionales posteriores a la suscripción: `topic_regex`, `topic_exclude_regex`, `payload_contains`, `json_required_keys`, `json_field_equals`
- metadatos consistentes en lectura real y `dry_run`: `requested_max_messages`, `received_messages`, `filtered_out_messages` y `retained_skipped_messages`
- manejo estructurado de payload JSON inválido cuando se fuerza `payload_mode=json`

## Discover / preflight
`discover()` en `mqtt` es deliberadamente **preflight/advisory**, no inventario del broker.

Devuelve:
- modo runtime (`offline`, `dry_run`, `live`)
- resumen de conexión/transport/TLS/timeouts
- campos de `query` soportados
- recordatorio explícito de que MQTT no ofrece un catálogo autoritativo estándar de topics

Úsalo para guiar lecturas reales y validar la forma runtime-facing antes de `read()`.

## Ejemplo de uso desde OpenClaw
```bash
python3 scripts/test_connector.py --connector mqtt --dry-run
python3 scripts/test_connector.py --connector mqtt --dry-run --read --query-json '{"topic":"factory/line1/#","topic_regex":"^factory/line1/telemetry","json_field_equals":{"device.status":"running"}}'
```

## JSON esperado
Devuelve el schema común con `connector`, `status`, `source`, `timestamp`, `data`, `elapsed_seconds`, `error`.

Cada record puede incluir:
- `topic`
- `qos`
- `retain`
- `duplicate`
- `mid`
- `payload`
- `payload_type`
- `payload_size_bytes`
- `received_at`

## Limitaciones reales de la librería
- `paho-mqtt` necesita un network loop activo; sin `loop_start()`/`loop_forever()` no procesa tráfico ni callbacks.
- La sesión persistente de Paho se guarda solo en memoria del proceso; un restart puede perder mensajes QoS 1/2 en vuelo.
- Con `clean_session=True`, Paho puede re-publicar QoS>0 al reconectar, lo que puede duplicar QoS 2.
- Los filtros de topic/payload se aplican después de recibir mensajes ya entregados por el broker para los topics suscritos; afinan el resultado devuelto, pero no convierten el conector en un router/selectivo a nivel broker.
- Este conector sirve para lecturas acotadas, no reemplaza un consumidor streaming 24/7.

## Errores comunes
- host/puerto incorrectos
- credenciales inválidas o ACL insuficiente
- timeout esperando CONNACK o SUBACK
- certificados/CA inválidos
- esperar lectura tipo polling sin suscribirse a un topic válido

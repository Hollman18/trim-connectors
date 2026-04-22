# mqtt_sparkplug_b

- Category: iot
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: paho-mqtt (+ local manual protobuf decoding for Sparkplug payloads)

## Purpose
Conector Sparkplug B pragmático para este repo: reutiliza el transporte MQTT endurecido existente y añade semántica Sparkplug B realista sobre topics, descubrimiento acotado y decoding local de `Payload` protobuf para métricas comunes.

## Qué cubre localmente
- conexión MQTT/TLS/WSS vía el conector `mqtt`
- namespace/topic Sparkplug B (`namespace/group_id/message_type/edge_node_id[/device_id]`)
- soporte explícito de `NBIRTH`, `DBIRTH`, `NDATA`, `DDATA`, `NDEATH`, `DDEATH`, `NCMD`, `DCMD` y `STATE`
- construcción de topics a partir de `group_id`, `edge_node_id`, `device_id`, `message_types`
- decoding local de payload Sparkplug B para campos principales del `Payload` protobuf:
  - `timestamp`
  - `seq`
  - `uuid`
  - `metrics[]`
  - tipos escalares frecuentes (`Int*`, `UInt*`, `Float`, `Double`, `Boolean`, `String`, `Bytes`)
  - metadata básica
- discover por muestreo temporal de topics vistos
- dry-run con muestra estructurada

## Qué NO promete sin entorno real
- validación contra broker Sparkplug B real
- credenciales reales
- topics/namespaces reales del cliente
- payloads reales con toda la variedad del ecosistema
- cobertura semántica completa de `DataSet`, `Template`, `PropertySet` complejos o extensiones propietarias

## Minimal config
```json
{
  "host": "broker.local"
}
```

## Recommended config
```json
{
  "host": "broker.local",
  "port": 8883,
  "client_id": "trim-spb-reader-01",
  "username": "env:MQTT_USERNAME",
  "password": "env:MQTT_PASSWORD",
  "tls": true,
  "ca_certs": "/etc/ssl/certs/ca-certificates.crt",
  "namespace": "spBv1.0",
  "group_id": "site-a",
  "edge_node_id": "+",
  "device_id": "+",
  "read_message_types": ["NBIRTH", "DBIRTH", "NDATA", "DDATA"],
  "discovery_message_types": ["NBIRTH", "DBIRTH", "NDATA", "DDATA", "NDEATH", "DDEATH"],
  "include_state_topic": true,
  "scada_host_id": "+",
  "protobuf_decode_mode": "auto",
  "discovery_timeout_seconds": 5,
  "max_discovered_entities": 100
}
```

## Query examples
### Read by Sparkplug selectors
```json
{
  "group_id": "site-a",
  "edge_node_id": "edge-01",
  "device_id": "device-01",
  "message_types": ["DDATA"],
  "max_messages": 1,
  "read_timeout_seconds": 3
}
```

Genera topic:
```text
spBv1.0/site-a/DDATA/edge-01/device-01
```

### Read node-level traffic
```json
{
  "group_id": "site-a",
  "edge_node_id": "edge-01",
  "message_types": ["NBIRTH", "NDATA", "NDEATH"],
  "max_messages": 10
}
```

### Read STATE topic
```json
{
  "include_state_topic": true,
  "scada_host_id": "+",
  "message_types": ["STATE"],
  "max_messages": 5
}
```

### Direct topic override
```json
{
  "topic": "spBv1.0/site-a/DDATA/edge-01/device-01",
  "max_messages": 1
}
```

## Payload decoding behavior
`protobuf_decode_mode` soporta:
- `auto`: intenta decode Sparkplug protobuf manual; si falla, devuelve binario con error estructurado
- `manual`: fuerza el decoder protobuf manual del repo
- `binary`: no intenta interpretar protobuf; devuelve base64 + tamaño
- `base64`
- `hex`

## Discover honesto
`discover()`:
- en `dry_run`: devuelve el plan de topics derivado de la config
- en live: hace `subscribe -> sample -> unsubscribe`
- sólo reporta topics Sparkplug observados durante la ventana
- no inventa catálogo completo del broker

## Result enrichment
Además de los campos Sparkplug por record, `test()` y `discover()` exponen preflight útil (`discovery_message_types`, `state_topic_prefix`, `protobuf_decode_mode`, límites de muestreo) y el dry-run reporta `requested_max_messages` / `received_messages` para quedar alineado con el conector MQTT base.

Cada record puede incluir:
- `sparkplug.namespace`
- `sparkplug.group_id`
- `sparkplug.message_type`
- `sparkplug.edge_node_id`
- `sparkplug.device_id`
- `sparkplug.entity_type`
- `sparkplug.metric_count`
- `sparkplug.seq`
- `sparkplug.timestamp`

## Notes
El diseño elegido para este repo es deliberado:
- **runtime**: Python
- **broker client**: `paho-mqtt`
- **decoder**: parser protobuf manual para el subconjunto útil y defendible localmente

Eso evita bloquear la implementación en dependencias externas o en un broker real, y deja la única deuda donde corresponde: entorno real.

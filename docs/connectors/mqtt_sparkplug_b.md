# mqtt_sparkplug_b

## Qué investigué y decisión tomada
Sparkplug B no es simplemente “MQTT con otro nombre”: añade tres piezas concretas y defendibles:

1. **topic namespace bien definido**
   - forma principal: `namespace/group_id/message_type/edge_node_id[/device_id]`
   - verbos típicos: `NBIRTH`, `DBIRTH`, `NDATA`, `DDATA`, `NDEATH`, `DDEATH`, `NCMD`, `DCMD`
2. **payload binario protobuf** con `Payload`, `Metric`, `MetaData`, alias y secuencia
3. **STATE management** con topic específico `STATE/<scada_host_id>`

Para este repo, la vía más razonable no era intentar un stack Sparkplug completo con dependencias pesadas y promesas imposibles sin broker real. La opción sólida localmente es:

- **Sparkplug B = conector especializado sobre MQTT endurecido**
- **semántica** = parsing y construcción de topics Sparkplug
- **payload** = decoding protobuf manual del subconjunto útil/localmente verificable
- **discover** = muestreo acotado de tráfico observado, no catálogo mágico del broker

## Runtime elegido
- **Python**
- **paho-mqtt** para transporte
- **decoder protobuf manual embebido** para Sparkplug `Payload`

### Por qué
- el repo ya es Python-first
- ya existe `mqtt` endurecido con TLS/WSS/retries/logging/tests
- Sparkplug B monta encima de MQTT, así que reutilizar `mqtt` reduce riesgo
- localmente no dependemos de broker real ni de instalar toolchains protobuf para ofrecer valor
- el parser manual cubre bien birth/data/metrics comunes y degrada con error estructurado cuando el payload excede el subconjunto implementado

## Qué cubre exactamente el conector
1. conexión a broker MQTT con hardening heredado
2. construcción de topic filters Sparkplug desde selectores (`group_id`, `edge_node_id`, `device_id`, `message_types`)
3. parsing de topics Sparkplug y `STATE`
4. lectura de mensajes con enriquecimiento `sparkplug`
5. decoding local de `Payload` protobuf para:
   - `timestamp`
   - `seq`
   - `uuid`
   - `metrics[]`
   - escalares comunes (`int/long/float/double/bool/string/bytes`)
   - metadata básica
6. discover live por muestreo temporal de topics Sparkplug vistos
7. dry-run con payload de muestra y metadata útil

## Qué NO cubre exactamente
No cubre —y está explicitado para no sobreprometer—:

- garantía de compatibilidad con cualquier broker/namespace Sparkplug sin validación real
- payloads propietarios o extensiones protobuf de terceros
- decoding completo y profundo de `DataSet`, `Template`, `PropertySet`, `PropertySetList`
- publicación de `NCMD`/`DCMD` o escritura activa
- modelado completo de sesión Sparkplug host application / primary application state
- certificación de conformidad Sparkplug sobre infraestructura viva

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
  "client_id": "trim-spb-reader-01",
  "username": "env:MQTT_USERNAME",
  "password": "env:MQTT_PASSWORD",
  "tls": true,
  "ca_certs": "/etc/ssl/certs/ca-bundle.crt",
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

## Query soportada
### Selectores Sparkplug device-level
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

Topic resultante:
```text
spBv1.0/site-a/DDATA/edge-01/device-01
```

### Node-level
```json
{
  "group_id": "site-a",
  "edge_node_id": "edge-01",
  "message_types": ["NBIRTH", "NDATA", "NDEATH"],
  "max_messages": 10
}
```

### STATE
```json
{
  "include_state_topic": true,
  "scada_host_id": "+",
  "message_types": ["STATE"],
  "max_messages": 5
}
```

### Topic directo
```json
{
  "topic": "spBv1.0/site-a/NBIRTH/edge-01",
  "max_messages": 1
}
```

## Modo de decoding
`protobuf_decode_mode`:
- `auto`: intenta decode manual del protobuf Sparkplug; si falla, devuelve binario con `decode_error`
- `manual`: igual que `auto` pero explícito
- `binary`: no parsea protobuf
- `base64`
- `hex`

## Discover honesto
`discover()` funciona así:
- **dry_run**: devuelve el plan de suscripción derivado de la config
- **live**: `subscribe -> sample -> unsubscribe`
- devuelve sólo topics Sparkplug observados
- no pretende enumerar exhaustivamente un broker ni adivinar devices sin tráfico

## Endurecimiento implementado
- validación fuerte de `namespace`, IDs, wildcards y verbos Sparkplug
- separación entre topics node/device/state
- reuse de TLS/WSS/retry/logging/sanitización del conector `mqtt`
- decoder protobuf local con fallback estructurado si el payload no encaja
- enriquecimiento de records con bloque `sparkplug`
- discover bounded y explícitamente no autoritativo
- preservación del contrato JSON común del repo

## Campos añadidos por el conector
Por record:
- `sparkplug.matches_sparkplug`
- `sparkplug.namespace`
- `sparkplug.group_id`
- `sparkplug.message_type`
- `sparkplug.edge_node_id`
- `sparkplug.device_id`
- `sparkplug.entity_type`
- `sparkplug.metric_count`
- `sparkplug.seq`
- `sparkplug.timestamp`

En metadata:
- `namespace`
- `message_types`
- `include_state_topic`
- `requested_max_messages`
- `received_messages`
- `read_timeout_seconds`
- `sparkplug_records`
- `unmatched_records`
- `decoded_metric_total`
- `observed_entities`
- `scope`

En `test()` / `discover()` también expone preflight runtime-facing útil:
- `discovery_message_types`
- `state_topic_prefix`
- `protobuf_decode_mode`
- límites de muestreo (`max_discovered_entities`)

## Ejemplos de uso
```bash
python3 scripts/test_connector.py --connector mqtt_sparkplug_b --dry-run
python3 scripts/test_connector.py --connector mqtt_sparkplug_b --dry-run --read --query-json '{"group_id":"site-a","edge_node_id":"edge-01","device_id":"device-01","message_types":["DDATA"]}'
```

## Referencias conceptuales usadas
- Eclipse Tahu / Sparkplug B topic namespace y payload protobuf publicados públicamente
- práctica industrial de Sparkplug B sobre MQTT con birth/data/death/command topics
- distinción explícita entre conectividad MQTT genérica y perfil Sparkplug B

## Limitaciones reales pendientes solo por entorno
- broker real
- credenciales reales
- `group_id`/`edge_node_id`/`device_id` reales
- topics `STATE`/birth/data reales
- payloads reales para validar compatibilidad amplia

## Estado de madurez real
**implemented-v2-hardened (local)**.

Fuerte a nivel local para connect/test/read/discover y semántica topic/payload básica de Sparkplug B. Aún no `lab-tested` ni `field-tested` porque falta broker/namespace/payloads reales.

# unified_namespace

## Qué investigué y decisión tomada
Un **Unified Namespace (UNS)** en industria no suele ser un protocolo nuevo independiente: en la práctica normalmente se materializa como una **taxonomía de topics MQTT + convenciones de payload + ACLs + gobierno de nombres**. Eso encaja bien con la literatura operativa de MQTT sobre jerarquías de topics, wildcards y patrones de suscripción, y también con la realidad del mercado: muchas implementaciones UNS terminan siendo un broker MQTT con una estructura corporativa de topics por sitio/línea/activo/tipo de dato.

Para este repo, la vía más razonable no era inventar otro transporte ni mezclarlo con Sparkplug B completo. Ya existe `mqtt_sparkplug_b` como variante separada y `mqtt` como transporte endurecido. Por tanto, la opción más sólida localmente es:

- **UNS = conector especializado sobre MQTT**
- **scope** = acceso a namespace por taxonomía de topics
- **semántica** = configurable por `taxonomy_levels` y `namespace_roots`
- **lectura** = suscripción acotada y parsing de topics

## Runtime elegido
- **Python**
- **paho-mqtt**

### Por qué
- el repo es Python-first
- ya existe un conector MQTT local endurecido y con tests
- `paho-mqtt` resuelve bien TLS/WSS/callbacks/reconnect para este alcance
- permite maximizar implementación local reutilizando código probado en vez de abrir otra superficie de bugs con un runtime nuevo

## Qué cubre exactamente el conector
Este conector cubre el caso más realista y portable de UNS localmente:

1. conexión a broker MQTT
2. lectura de mensajes desde un namespace topic-based
3. construcción de filtros MQTT desde selectores UNS
4. enriquecimiento del resultado con parsing de topic a niveles de namespace
5. descubrimiento limitado por muestreo temporal de topics observados

## Qué NO cubre exactamente
No cubre —porque no sería honesto prometerlo sin entorno real—:

- una ontología universal de UNS válida para cualquier empresa
- catálogo completo del broker sin tráfico real
- validación del payload contra modelo de negocio real
- Sparkplug B completo o descubrimiento NBIRTH/DBIRTH/metrics semántico
- escritura/publicación o gobierno activo del namespace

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
  "client_id": "trim-uns-reader-01",
  "username": "env:UNS_USERNAME",
  "password": "env:UNS_PASSWORD",
  "tls": true,
  "ca_certs": "/etc/ssl/certs/ca-bundle.crt",
  "namespace_mode": "mqtt_topic_taxonomy",
  "namespace_roots": ["uns"],
  "taxonomy_levels": ["site", "area", "line", "cell", "asset", "data_type"],
  "default_selectors": {
    "site": "plant1"
  },
  "default_qos": 0,
  "discovery_topics": ["uns/#"],
  "discovery_timeout_seconds": 5,
  "max_discovered_topics": 100
}
```

## Query soportada
### Topic directo
```json
{
  "topic": "uns/plant1/assembly/line1/cellA/robot7/state",
  "max_messages": 1
}
```

### Selectores UNS
```json
{
  "namespace_root": "uns",
  "site": "plant1",
  "area": "assembly",
  "line": "line1",
  "cell": "+",
  "asset": "+",
  "data_type": "telemetry",
  "max_messages": 10,
  "read_timeout_seconds": 3
}
```

Filtro generado:
```text
uns/plant1/assembly/line1/+/+/telemetry
```

### Descendant matching opcional
```json
{
  "site": "plant1",
  "area": "assembly",
  "line": "line1",
  "asset": "robot7",
  "data_type": "telemetry",
  "include_descendants": true
}
```

Filtro generado:
```text
uns/plant1/assembly/line1/+/robot7/telemetry/#
```

### Extensión de cola
```json
{
  "site": "plant1",
  "area": "assembly",
  "line": "line1",
  "cell": "cellA",
  "asset": "robot7",
  "data_type": "telemetry",
  "tail_segments": ["joint1", "temperature"]
}
```

## Discover honesto
`discover()` funciona así:

- **dry_run**: devuelve forma configurada del namespace
- **live**: hace `subscribe -> sample -> unsubscribe`
- devuelve solo topics observados durante la ventana configurada
- si no hay tráfico o no hay permisos ACL, descubrirá poco o nada

Eso es deliberado: en MQTT/UNS no existe garantía universal de “enumerar todo” el espacio lógico del broker sin soporte específico del entorno.

## Endurecimiento implementado
- validación fuerte de `namespace_mode`, `taxonomy_levels`, `namespace_roots`, `default_qos`, discovery y selectores
- `include_descendants` explícito para extender el filtro con `/#` sin tener que escribir topics manualmente
- parsing de namespace más estricto: un topic no se marca como taxonomy match si su root no pertenece a `namespace_roots` configurados (salvo sys topics permitidos)
- reutilización del hardening de `mqtt`: TLS, WSS, retries, logging, sanitización de secretos, timeouts, filtros de payload
- alias prácticos (`measurement`, `datatype`, `type` -> `data_type`)
- enriquecimiento de cada record con bloque `namespace`
- distinción clara entre descubrimiento real y shape configurado
- preservación del contrato JSON común del repo

## Campos añadidos por el conector
Por record:
- `namespace.namespace_mode`
- `namespace.namespace_root`
- `namespace.levels`
- `namespace.extra_segments`
- `namespace.matches_taxonomy`

En metadata:
- `namespace_mode`
- `taxonomy_levels`
- `namespace_roots`
- `uns_selector_map`
- `include_descendants`
- `parsed_namespace_records`
- `unmatched_namespace_records`
- `scope`

## Ejemplos de uso
```bash
python3 scripts/test_connector.py --connector unified_namespace --dry-run
python3 scripts/test_connector.py --connector unified_namespace --dry-run --read --query-json '{"site":"plant1","area":"assembly","line":"line1","asset":"robot7","data_type":"state"}'
```

## Referencias conceptuales usadas
- buenas prácticas de MQTT sobre jerarquía de topics y wildcards
- patrón industrial común de UNS sobre broker MQTT
- separación explícita entre transporte MQTT genérico y perfiles más opinionados como Sparkplug B

## Limitaciones reales pendientes solo por entorno
- broker real
- taxonomy real de la empresa/planta
- payloads reales
- ACLs/credenciales reales
- validación de discover sobre tráfico vivo

## Estado de madurez real
**implemented-v2-hardened (local)**.

Fuerte a nivel local para el alcance escogido; aún no `lab-tested` ni `field-tested` porque falta broker/namespace/payloads reales.

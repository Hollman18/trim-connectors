# unified_namespace

## Qué es
Conector Trim para un **Unified Namespace (UNS)** implementado de forma realista como **taxonomía MQTT sobre topics**. No intenta inventar un estándar único de UNS: asume que el broker ya existe y que la organización del namespace vive en los topics MQTT y sus payloads.

## Enfoque técnico elegido
- Runtime: Python
- Librería recomendada: paho-mqtt
- Base reutilizada: hardening del conector `mqtt`
- Especialización añadida: construcción de filtros UNS, parsing de topics a niveles de namespace y descubrimiento acotado por muestreo

## Qué cubre este conector
- conectividad a broker MQTT/TLS/WSS
- lecturas acotadas de topics UNS
- construcción de topic filters desde selectores de negocio/operación
- parsing del topic en niveles UNS (`site`, `area`, `line`, `cell`, `asset`, `data_type` por defecto)
- descubrimiento limitado de topics observados durante una ventana de suscripción
- payloads JSON/texto/binario igual que el conector `mqtt`

## Qué NO cubre
- modelado semántico universal de todos los UNS del mercado
- catálogo autoritativo del broker sin tráfico real
- gobierno/validación de una taxonomy corporativa real
- Sparkplug B completo (ya existe `mqtt_sparkplug_b` como línea separada)
- inferencia garantizada de significado del payload sin contrato real de mensajes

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
  "discovery_topics": ["uns/#"],
  "discovery_timeout_seconds": 5,
  "max_discovered_topics": 100,
  "read_timeout_seconds": 5,
  "connect_timeout_seconds": 8,
  "keepalive_seconds": 60
}
```

## Cómo construir lecturas UNS
Hay dos modos:

### 1. Topic MQTT explícito
```json
{
  "topic": "uns/plant1/areaA/line2/cell01/packer07/state",
  "max_messages": 1
}
```

### 2. Selectores UNS
```json
{
  "namespace_root": "uns",
  "site": "plant1",
  "area": "packaging",
  "line": "line2",
  "cell": "+",
  "asset": "+",
  "data_type": "telemetry",
  "max_messages": 10,
  "payload_mode": "auto"
}
```

Eso genera un filtro equivalente a:
```text
uns/plant1/packaging/line2/+/+/telemetry
```

### Alias soportados
- `measurement` -> `data_type`
- `datatype` -> `data_type`
- `type` -> `data_type`

### Descendant matching
También puedes pedir descendientes por debajo del último nivel construido con `include_descendants: true`, que añade `/#` al filtro cuando todavía no existe un wildcard multinivel.

### Tail segments
Si tu taxonomy añade niveles extra al final, puedes usar:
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

## Respuesta enriquecida
Cada record añade:
- `namespace.namespace_mode`
- `namespace.namespace_root`
- `namespace.levels`
- `namespace.extra_segments`
- `namespace.matches_taxonomy`

Y los metadatos incluyen:
- `namespace_mode`
- `taxonomy_levels`
- `namespace_roots`
- `uns_selector_map`
- `parsed_namespace_records`
- `unmatched_namespace_records`
- `scope`

## Discover
`discover()` es **honesto y limitado**:
- en `dry_run` devuelve la forma configurada del namespace
- en conexión real hace `subscribe -> sample -> unsubscribe`
- solo devuelve topics **vistos durante la ventana configurada**
- no pretende ser un inventario total del broker

## Buenas prácticas reales de UNS soportadas por este diseño
- namespace jerárquico por topics MQTT
- selectores por sitio/área/línea/celda/activo/tipo de dato
- uso de wildcards MQTT `+` y `#` con validación estricta
- separación entre transporte MQTT y semántica de negocio del namespace
- posibilidad de múltiples roots (`uns`, `enterprise`, etc.)

## Errores comunes
- asumir que “UNS” implica un payload estándar: no, aquí solo se normaliza el acceso al topic taxonomy
- usar `#` en mitad del topic
- mezclar sys topics (`$SYS/...`) sin habilitarlos explícitamente
- esperar discover exhaustivo sin tráfico real o sin permisos ACL suficientes

## Estado de madurez honesto
Localmente puede considerarse **implemented-v2-hardened** para el alcance elegido: acceso a UNS basado en MQTT topic taxonomy con lectura, test, parseo y discovery acotado. Lo pendiente depende de entorno real: broker, ACLs, taxonomy corporativa, payloads y credenciales.

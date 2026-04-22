# Google Cloud Pub/Sub

## Qué es
Conector Trim para Google Cloud Pub/Sub basado en el cliente oficial de Python `google-cloud-pubsub`, orientado a:
- validar conectividad con Pub/Sub
- leer mensajes desde una **subscription** con `pull` síncrono
- inspeccionar metadata de **topics** y **subscriptions**
- descubrir inventario de topics/subscriptions y sus relaciones

## Runtime y librería elegidos
- **Runtime**: Python
- **Librería oficial**: `google-cloud-pubsub`

### Por qué esta elección
Es la opción más razonable para este repo porque:
- el repositorio ya es Python-first
- Google mantiene oficialmente este cliente
- cubre publisher/subscriber, paths, `pull`, `get_topic`, `get_subscription`, `list_topics`, `list_subscriptions` y `list_topic_subscriptions`
- evita inventar wrappers HTTP manuales sobre una API que ya tiene SDK robusto

## Qué cubre el conector
### `connect(config)`
- valida config
- soporta auth por:
  - ADC (`auth_mode=adc`)
  - service account file (`auth_mode=service_account_file`)
  - service account inline JSON (`auth_mode=service_account_info`)
- soporta override de endpoint con `api_endpoint`
- acepta `emulator_host` para escenarios locales/emulados
- permite `connect_check` configurable:
  - `none`
  - `topic`
  - `subscription`
  - `topics`
  - `subscriptions`

### `test()`
- devuelve el envelope común Trim
- verifica que el conector está conectado
- ejecuta checks ligeros de inventario (`list_topics` / `list_subscriptions`)
- si hay `topic` o `subscription` configurados, también consulta metadata puntual

### `read(query)`
Soporta 3 modos:
- `pull`: lectura de mensajes desde subscription con `SubscriberClient.pull(...)`
- `subscription`: metadata de una subscription
- `topic`: metadata de un topic

En `pull`:
- normaliza nombres cortos o full paths
- permite `max_messages`
- permite `ack_messages=true` para hacer ack después de leer
- autodetecta `utf8` vs `base64` para el campo `data`
- preserva `attributes`, `message_id`, `ordering_key`, `publish_time`, `ack_id`
- devuelve `status=partial` con `read_partial` o `read_empty` cuando Pub/Sub retorna menos mensajes de los pedidos o ninguno, para que la capa runtime no tenga que reinterpretar un `ok` engañoso

### `discover()`
- devuelve primero un registro de `scope` con el proyecto/configuración efectiva usada por la sesión
- devuelve un `inventory_summary` con conteos y retry metadata de topics/subscriptions
- lista topics del proyecto
- lista subscriptions del proyecto
- opcionalmente lista `topic -> subscriptions`
- limita explícitamente la expansión de relaciones topic/subscription para evitar descubrimientos desbordados
- devuelve registros útiles para inventario rápido y mapping runtime-friendly

## Lo que NO cubre hoy
Esto queda explícitamente fuera del alcance actual del conector:
- publish de mensajes
- streaming pull de larga vida
- create/update/delete de topics o subscriptions
- seek/snapshots
- schema registry de Pub/Sub en profundidad
- exactly-once tuning, flow-control fino o lease management avanzado
- métricas operativas reales del proyecto

## Configuración mínima típica
```json
{
  "project_id": "my-gcp-project",
  "subscription": "orders-sub"
}
```

## Configuración con service account file
```json
{
  "project_id": "my-gcp-project",
  "subscription": "orders-sub",
  "auth_mode": "service_account_file",
  "service_account_json_path": "env:GCP_SERVICE_ACCOUNT_JSON_PATH"
}
```

## Configuración con service account inline
```json
{
  "project_id": "my-gcp-project",
  "topic": "orders",
  "subscription": "orders-sub",
  "auth_mode": "service_account_info",
  "service_account_info": "env:GCP_SERVICE_ACCOUNT_INFO_JSON"
}
```

## Configuración útil completa
```json
{
  "project_id": "my-gcp-project",
  "topic": "orders",
  "subscription": "orders-sub",
  "auth_mode": "adc",
  "connect_check": "subscription",
  "timeout_seconds": 20,
  "connect_timeout_seconds": 10,
  "read_timeout_seconds": 15,
  "max_retries": 3,
  "retry_base_delay_seconds": 0.5,
  "retry_backoff_multiplier": 2.0,
  "retry_max_delay_seconds": 4.0,
  "retry_total_time_budget_seconds": 15,
  "pull_max_messages": 10,
  "ack_messages": false,
  "data_encoding": "auto",
  "discover_max_results": 50,
  "include_topic_subscriptions": true,
  "include_subscription_details": true,
  "include_topic_details": true
}
```

## Ejemplos de uso
### test dry-run
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector google_pubsub --dry-run
```

### read dry-run
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector google_pubsub --dry-run --read --query-json '{"mode":"pull","subscription":"orders-sub"}'
```

### tests unitarios
```bash
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_google_pubsub
```

## Errores y retries
El conector intenta devolver errores estructurados en vez de reventar:
- `config_error`
- `auth_error`
- `read_error`
- `transient_connection_error`
- `permanent_connection_error`

También reutiliza la política común de retries del core para fallos transitorios.

## Estado honesto
Estado local real: **implemented-v2**.

Qué significa de verdad:
- sí está implementado localmente con cliente oficial, config robusta, dry-run, lectura, discovery, manifest, docs y tests
- sí tiene un grado razonable de madurez para integración local/offline y para enchufarse a GCP real
- **no** está field-tested todavía en este repo porque aquí no hubo proyecto/credenciales/topics/subscriptions/permisos reales

## Pendiente solo por entorno real
Lo único que sigue pendiente tras esta implementación local es:
- proyecto GCP real
- credenciales reales
- topics/subscriptions reales
- permisos IAM reales

Si eso existe, el siguiente paso ya no es desarrollar el conector: es validarlo contra el entorno real.

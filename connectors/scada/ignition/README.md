# ignition

- Category: scada
- Status: implemented-v2
- Auth: credentials / bearer / session-cookie over HTTP
- Recommended library: requests

## Purpose
Connector HTTP-first para Inductive Automation Ignition orientado a integraciones externas reales.

Este conector **no intenta hablar con APIs Java internas del gateway ni con scripting Jython embebido directamente**. En Ignition, las funciones como `system.tag.readBlocking`, `system.tag.browse` y `system.tag.queryTagHistory` existen dentro del gateway/designer/session; para exponerlas a un sistema externo normalmente hace falta un proyecto **Web Dev** (u otro endpoint HTTP custom en el gateway) que las envuelva.

## Qué implementa
- `connect()` con validación robusta de config, auth y endpoints
- `test()` con chequeo de reachability del gateway (`/StatusPing`), healthcheck HTTP opcional del proyecto Web Dev y resumen de endpoints/preflight
- `read()` para:
  - lectura actual de tags (`operation=current`)
  - histórico (`operation=history`)
  - petición HTTP custom (`operation=request`)
- `discover()` con browse remoto si existe endpoint de browse, o resumen honesto de limitaciones/configuración si no existe, incluyendo `endpoint_summary`
- retries, mapeo estructurado de errores HTTP, redacción de secretos en logs y `dry_run`

## Runtime elegido
**Python + requests**.

Motivo:
- la integración remota realista con Ignition para un conector externo suele ser HTTP(S)
- `requests` ya encaja con el core actual del repo
- el SDK Java de Ignition sirve para desarrollar módulos dentro del ecosistema Ignition, no para un conector externo liviano de Trim
- no existe una API REST universal oficial de tags/historian para todos los gateways; el patrón práctico es Web Dev o endpoint custom

## Configuración mínima recomendada
```json
{
  "host": "ignition-gateway.local",
  "port": 8043,
  "use_tls": true,
  "project": "trim_api",
  "auth_mode": "basic",
  "username": "env:IGNITION_USERNAME",
  "password": "env:IGNITION_PASSWORD"
}
```

Equivalente con `base_url`:
```json
{
  "base_url": "https://ignition-gateway.local:8043",
  "project": "trim_api",
  "auth_mode": "basic",
  "username": "env:IGNITION_USERNAME",
  "password": "env:IGNITION_PASSWORD"
}
```

## Endpoints por defecto
Si `integration_mode=webdev`, el conector asume por defecto:
- gateway health: `/StatusPing`
- base Web Dev: `/system/webdev/{project}`
- API prefix: `/api/v1`
- read: `/tags/read`
- browse: `/tags/browse`
- history: `/tags/history`
- healthcheck del proyecto: `/health`

Eso produce URLs como:
- `https://host:8043/StatusPing`
- `https://host:8043/system/webdev/trim_api/api/v1/tags/read`
- `https://host:8043/system/webdev/trim_api/api/v1/tags/browse`
- `https://host:8043/system/webdev/trim_api/api/v1/tags/history`

Todos estos paths pueden sobreescribirse en config.

## Auth soportada
`auth_mode` puede ser:
- `none`
- `basic`
- `bearer`
- `session`

### Basic auth
```json
{
  "auth_mode": "basic",
  "username": "env:IGNITION_USERNAME",
  "password": "env:IGNITION_PASSWORD"
}
```

### Bearer token
```json
{
  "auth_mode": "bearer",
  "access_token": "env:IGNITION_TOKEN"
}
```

### Session cookie
```json
{
  "auth_mode": "session",
  "session_cookie": "JSESSIONID=..."
}
```

## Read model
### 1) Lectura actual de tags
```json
{
  "operation": "current",
  "paths": [
    "[default]Plant/Line1/Speed",
    "[default]Plant/Line1/State"
  ]
}
```

Payload esperado hacia el endpoint custom/Web Dev:
```json
{
  "paths": [
    "[default]Plant/Line1/Speed",
    "[default]Plant/Line1/State"
  ]
}
```

Opcionales:
- `include_quality`
- `include_timestamp`
- `include_properties`
- `provider`
- `timeout_ms`
- `payload` para extender el body
- `params`, `headers`, `method`
- `record_path` si el JSON remoto devuelve los registros en otra ruta

### 2) Histórico
```json
{
  "operation": "history",
  "paths": [
    "[default]Plant/Line1/Speed"
  ],
  "start_date": "2026-04-19T00:00:00Z",
  "end_date": "2026-04-19T01:00:00Z",
  "return_size": 60,
  "aggregation_mode": "Average"
}
```

Se soportan además:
- `return_format`
- `column_names`
- `interval_hours`, `interval_minutes`, `interval_seconds`
- `range_hours`, `range_minutes`, `range_seconds`
- `aggregation_modes`
- `include_bounding_values`
- `validate_sc_exec`
- `no_interpolation`
- `ignore_bad_quality`
- `timeout_ms`
- `payload`

### 3) Request HTTP custom
Útil cuando el proyecto expone endpoints fuera del esquema sugerido:
```json
{
  "operation": "request",
  "method": "GET",
  "path": "/system/webdev/trim_api/custom/assets",
  "params": {
    "line": "L1"
  }
}
```

También acepta URL absoluta:
```json
{
  "operation": "request",
  "method": "POST",
  "path": "https://gateway.example.com/system/webdev/trim_api/api/v1/tags/read",
  "json": {
    "paths": ["[default]Tag1"]
  }
}
```

## discover()
`discover()` intenta llamar el endpoint de browse configurado y devuelve una vista previa de nodos.

Config útil para discovery:
```json
{
  "discover_root_path": "[default]",
  "discover_filter": {
    "tagType": "AtomicTag"
  },
  "discover_recursive": true,
  "discover_max_results": 200,
  "discover_preview_limit": 50
}
```

## dry_run
`dry_run=true` permite validar configuración y obtener preview de requests sin conexión real.

Ejemplo:
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector ignition --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector ignition --dry-run --read --query-json '{"operation":"current","paths":["[default]Plant/Line1/Speed"]}'
```

## Ejemplo de Web Dev wrapper sugerido en Ignition
El conector asume que tú expones endpoints HTTP propios. Un wrapper típico en Web Dev podría:
- `POST /api/v1/tags/read` → usar `system.tag.readBlocking(paths)`
- `POST /api/v1/tags/browse` → usar `system.tag.browse(path, filter)`
- `POST /api/v1/tags/history` → usar `system.tag.queryTagHistory(...)`
- `GET /api/v1/health` → devolver estado simple JSON

## Respuestas soportadas
El conector intenta normalizar varias formas razonables de JSON remoto:
- `{"results": [...]}`
- `{"records": [...]}`
- `{"data": {"results": [...]}}`
- `{"tags": [...]}`
- `{"rows": [...]}`
- `[{...}, {...}]`

Si no encuentra una colección estándar, devuelve el JSON completo como un solo record.

## Hardening aplicado
- validación estricta de `base_url`/`host`, puertos, timeouts y métodos HTTP
- soporte de `env:VARIABLE` vía core del repo
- reintentos con backoff para timeouts/errores transitorios HTTP
- mapeo estructurado de `401/403`, `404`, `429`, `5xx`, TLS y connection errors
- sanitización de credenciales, cookies y headers sensibles en logs y previews
- `preflight_on_connect` configurable para reachability temprana al gateway
- `record_path` configurable para adaptarse a wrappers Web Dev heterogéneos

## Limitaciones reales de Ignition que importan
- Ignition **no ofrece una REST API remota universal de tags/historian** lista para cualquier cliente externo.
- `system.tag.readBlocking`, `system.tag.browse` y `system.tag.queryTagHistory` son APIs de scripting dentro del gateway; externamente hay que envolverlas.
- La forma exacta de auth depende de cómo se publique/proteja el recurso Web Dev y de la seguridad del gateway/proyecto.
- `discover()` solo puede ser tan bueno como el endpoint de browse remoto expuesto por el proyecto.

## Errores comunes esperables en entorno real
- gateway accesible pero proyecto Web Dev no desplegado
- endpoint custom existe, pero el recurso/proyecto/path no coincide
- autenticación del gateway válida, pero el endpoint Web Dev no permite ese rol/usuario
- tags válidos en Designer pero provider/path distinto desde el wrapper remoto
- historian sin permisos o sin historia habilitada en esos tags

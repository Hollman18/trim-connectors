# sepasoft_mes

- Category: mes
- Status: implemented-locally-hardened
- Auth: basic / bearer / session-cookie / api-key-header / none
- Recommended library: requests

## Integration decision

El camino realista para un conector externo de Trim hacia **Sepasoft MES** no es intentar hablar con APIs Java/Jython internas del gateway, sino consumir una **superficie HTTP norte** publicada por Ignition:

- **Ignition Web Dev** con recursos Python/Jython del proyecto
- o **endpoint HTTP custom** equivalente en el gateway/reverse proxy

Sepasoft MES vive dentro del ecosistema Ignition. Las funciones realmente útiles suelen estar disponibles desde scripting/gateway scope y desde la configuración del proyecto, no como una REST pública universal y homogénea para cualquier instalación. Por eso, la implementación de este repo se enfoca en el patrón más defensable y reusable: **Sepasoft-over-Ignition HTTP wrapper**.

## Qué implementa

- `connect()` con validación robusta de config, auth, URLs y timeouts
- `test()` con preflight de gateway (`/StatusPing`) y healthcheck del wrapper opcional
- `read()` con:
  - `operation=resource` para lecturas de recursos MES expuestos por el wrapper
  - `operation=request` para peticiones HTTP arbitrarias en el mismo gateway/surface
- `discover()` con:
  - resumen honesto de capacidades/configuración
  - lectura opcional de `capabilities_url`
  - lectura opcional de `discover_url`
- `profiles` para presets reutilizables
- `dry_run` con preview sanitizado de la request
- retries/backoff, sanitización de secretos, mapeo estructurado de errores HTTP y soporte de paginación por next-link/cursor

## Runtime elegido

**Python + requests**.

Motivos:

- el patrón de integración es HTTP(S)
- el repo ya está endurecido en Python-first
- no hay ventaja local real en usar Java/.NET para un cliente externo de este tipo
- permite pruebas unitarias robustas sin depender de un gateway real

## Configuración mínima recomendada

```json
{
  "base_url": "https://ignition-gateway.local:8043",
  "project": "trim_api",
  "integration_mode": "webdev",
  "auth_mode": "basic",
  "username": "env:IGNITION_USERNAME",
  "password": "env:IGNITION_PASSWORD"
}
```

Alternativa por host/port:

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

## Endpoints por defecto

Si `integration_mode=webdev`, el conector asume por defecto:

- gateway health: `/StatusPing`
- base Web Dev: `/system/webdev/{project}`
- API prefix: `/api/v1`
- health: `/health`
- capabilities: `/mes/capabilities`
- read: `/mes/read`
- discover: `/mes/discover`

Eso produce URLs típicas como:

- `https://host:8043/StatusPing`
- `https://host:8043/system/webdev/trim_api/api/v1/health`
- `https://host:8043/system/webdev/trim_api/api/v1/mes/capabilities`
- `https://host:8043/system/webdev/trim_api/api/v1/mes/read`
- `https://host:8043/system/webdev/trim_api/api/v1/mes/discover`

Todos los paths pueden sobreescribirse.

## Auth soportada

`auth_mode` puede ser:

- `none`
- `basic`
- `bearer`
- `session`
- `api_key_header`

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
  "session_cookie_name": "JSESSIONID",
  "session_id": "env:IGNITION_SESSION_ID"
}
```

### API key header

```json
{
  "auth_mode": "api_key_header",
  "api_key_header": "X-API-Key",
  "api_key": "env:SEPASOFT_WRAPPER_KEY"
}
```

## Read model

### 1) `operation=resource`

Este es el modo principal. El conector construye un payload genérico para un wrapper norte compatible:

```json
{
  "operation": "resource",
  "resource": "production_runs",
  "site": "Monterrey",
  "line": "L1",
  "fields": ["id", "status", "startTime"],
  "filters": {
    "status": "ACTIVE"
  },
  "sort": {
    "startTime": "desc"
  },
  "limit": 100,
  "offset": 0
}
```

Campos soportados por el payload builder:

- `resource` / `dataset` / `entity` / `operation_name`
- `action`
- `scope`
- `site`
- `area`
- `line`
- `cell`
- `equipment`
- `since`
- `until`
- `cursor`
- `fields` (lista)
- `filters` (objeto)
- `sort` (objeto)
- `options` (objeto)
- `context` (objeto)
- `include_schema`
- `include_totals`
- `response_shape`
- `payload` para añadir/extender el body final
- `limit`, `offset`
- `record_path`
- `pagination_next_path`
- `pagination_cursor_param`

### 2) `operation=request`

Para wrappers que no siguen el contrato sugerido o para endpoints adicionales del proyecto:

```json
{
  "operation": "request",
  "method": "GET",
  "path": "/system/webdev/trim_api/api/v1/mes/custom/lines"
}
```

También acepta URL absoluta y `json`/`data`/`params`/`headers`.

## `profiles`

Se pueden declarar presets reutilizables en config:

```json
{
  "profiles": {
    "active_runs": {
      "operation": "resource",
      "resource": "production_runs",
      "filters": {"status": "ACTIVE"},
      "limit": 50
    },
    "equipment_tree": {
      "operation": "request",
      "method": "GET",
      "path": "/system/webdev/trim_api/api/v1/mes/equipment"
    }
  }
}
```

Luego:

```json
{
  "profile": "active_runs",
  "line": "L2"
}
```

## `discover()`

`discover()` devuelve siempre:

- capacidades declaradas del conector
- perfiles disponibles
- resumen de configuración útil

Y si existen endpoints:

- consulta `capabilities_url`
- consulta `discover_url`

Config útil:

```json
{
  "discover_scope": "site",
  "discover_site": "Monterrey",
  "discover_resource_type": "equipment",
  "discover_filters": {
    "includeChildren": true
  },
  "discover_preview_limit": 50
}
```

## `dry_run`

Permite validar configuración y ver la request que se enviaría sin requerir un gateway real.

Ejemplos:

```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector sepasoft_mes --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector sepasoft_mes --dry-run --read --query-json '{"operation":"resource","resource":"production_runs","line":"L1"}'
```

## Paginación soportada

El conector intenta continuar si la respuesta trae alguno de estos indicadores:

- `@odata.nextLink`
- `next`
- `next_link`
- `links.next`
- `paging.next`
- `metadata.next`
- `page.next`

También soporta cursor en body o fallback por `offset + limit` en `operation=resource` cuando aplica.

## Respuestas soportadas

El conector normaliza múltiples formas comunes de respuesta:

- `{"records": [...]}`
- `{"results": [...]}`
- `{"data": {"records": [...]}}`
- `{"data": {"results": [...]}}`
- `{"items": [...]}`
- `{"rows": [...]}`
- `{"value": [...]}`
- listas JSON simples

Si hace falta, usar `record_path`.

## Wrapper sugerido en Ignition

Este conector asume que el proyecto/gateway expone HTTP hacia lógica Sepasoft. Un patrón razonable sería:

- `GET /api/v1/health` → sanity check del proyecto
- `GET /api/v1/mes/capabilities` → lista de recursos expuestos por el wrapper
- `POST /api/v1/mes/read` → traducción del payload genérico hacia scripting/named queries/logic de Sepasoft
- `POST /api/v1/mes/discover` → navegación de modelos/recursos disponibles

El wrapper remoto podría internamente:

- llamar funciones de scripting Sepasoft/Ignition
- ejecutar Named Queries
- combinar datos de Sepasoft con tags/historian
- devolver JSON estable para consumo de Trim

## Lo que **sí** cubre este conector

- integración externa realista con Sepasoft MES vía superficie HTTP norte
- hardening local serio: config, auth, request shaping, retries, logs, pruebas, docs
- compatibilidad con wrappers heterogéneos de Ignition/Web Dev
- conectividad hacia gateways/proxies customer-specific una vez existan endpoints reales

## Lo que **no** cubre

No se afirma soporte universal para toda API interna o funcionalidad propietaria de Sepasoft.

Fuera de alcance:

- invocar directamente internals Java/Jython de Sepasoft desde fuera del gateway
- cobertura automática de todos los módulos MES/OEE/SPC/Track & Trace sin wrapper publicado
- garantías sobre nombres de recursos, shape de objetos y permisos de cada instalación
- write/update/delete semántico específico de cada proyecto si el wrapper no lo expone

## Riesgos/pendientes reales esperables

Los únicos pendientes válidos tras la implementación local son:

- gateway real
- proyecto Web Dev o endpoint custom real
- credenciales/tokens/sesiones reales
- roles/permisos reales
- paths reales del wrapper
- shape real de recursos publicados por ese wrapper

## Estado de madurez honesto

**implemented-locally-hardened**.

Eso significa:

- implementación local seria y usable
- tests unitarios y contractuales pasando localmente
- sin humo sobre validación de campo
- listo para conectar cuando exista el entorno Sepasoft/Ignition real

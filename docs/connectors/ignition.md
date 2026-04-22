# Ignition

## Qué investigué
Investigación enfocada en el ecosistema real de **Inductive Automation Ignition 8.1** para definir qué puede hacer honestamente un conector externo de Trim sin inventar APIs inexistentes.

### Hallazgos clave
1. **Web Dev module**
   - Ignition permite exponer recursos HTTP/REST dentro del gateway mediante el módulo **Web Dev**.
   - Las URLs siguen el patrón `http(s)://host:port/system/webdev/<project>/...`.
   - Los recursos Python implementan `doGet`, `doPost`, `doPut`, `doDelete`, etc. y devuelven un diccionario con claves como `json`, `html`, `file`, `bytes`, `response`, `contentType`.
   - Esto convierte a Web Dev en el mecanismo práctico para publicar APIs HTTP custom consumibles por un conector externo.

2. **Scripting de tags actual**
   - `system.tag.readBlocking(paths)` devuelve una lista de qualified values con `value`, `quality`, `timestamp`.
   - Eso sirve muy bien como backend de un endpoint `/tags/read` implementado en Web Dev.

3. **Browse de tags**
   - `system.tag.browse(path, filter)` devuelve resultados con campos como `fullPath`, `name`, `tagType`, `hasChildren`, y en tags atómicos también `dataType`, `valueSource`, `value`.
   - Hay filtros relevantes como `name`, `dataType`, `valueSource`, `tagType`, `typeId`, `quality`, `maxResults`, `recursive`.
   - Eso permite construir un endpoint remoto de discovery razonable.

4. **Histórico / historian**
   - `system.tag.queryTagHistory(...)` soporta `paths`, `startDate`, `endDate`, `returnSize`, `aggregationMode`, `returnFormat`, `intervalHours/Minutes/Seconds`, `rangeHours/Minutes/Seconds`, `includeBoundingValues`, `noInterpolation`, `ignoreBadQuality`, etc.
   - Devuelve un dataset tabular; típicamente un wrapper Web Dev deberá serializarlo a JSON antes de exponerlo a Trim.

5. **Auth y seguridad**
   - La autenticación remota usable por un conector externo depende del despliegue del gateway y del proyecto Web Dev: Basic auth, sesión/cookie, bearer token o seguridad custom en el recurso.
   - No hay una API universal única de auth para “leer tags por REST” en todos los proyectos Ignition.

6. **Limitación estructural importante**
   - El SDK Java de Ignition existe para desarrollo de módulos dentro de Ignition, pero **no es la mejor elección para un conector externo liviano**.
   - Para consumo remoto desde Trim, el patrón correcto y mantenible es HTTP(S) hacia Web Dev/custom endpoints.

## Runtime elegido
**Python + requests**.

### Por qué
- es el runtime por defecto del repo
- encaja con el core común, retries, tests y envelope JSON existente
- el integration surface remoto realista de Ignition es HTTP(S)
- evita sobredimensionar el problema con Java/SDK interno cuando el objetivo es un cliente externo
- permite `dry_run`, mocking local y test unitario robusto sin gateway real

## Alcance implementado
Se implementó un conector **HTTP-first** para Ignition con dos enfoques:
- **`integration_mode=webdev`**: asume un proyecto Web Dev siguiendo convenciones recomendadas
- **`integration_mode=custom_http`**: permite usar endpoints HTTP arbitrarios ya existentes

### connect()
- soporta `base_url` o `host` + `port` + `use_tls`
- valida tiempos, retries, métodos, auth y endpoints
- soporta auth `none`, `basic`, `bearer`, `session`
- construye URLs por defecto para Web Dev:
  - `/StatusPing`
  - `/system/webdev/{project}/api/v1/tags/read`
  - `/system/webdev/{project}/api/v1/tags/browse`
  - `/system/webdev/{project}/api/v1/tags/history`
  - `/system/webdev/{project}/api/v1/health`
- hace preflight opcional contra `/StatusPing`
- soporta `dry_run`

### test()
- valida reachability del gateway con `/StatusPing`
- si hay `healthcheck_url`, ejecuta healthcheck del proyecto Web Dev/custom endpoint
- devuelve `configured_endpoints` y un `preflight_summary` útil para trazabilidad runtime
- devuelve muestra de respuesta cuando aplica

### read()
Soporta tres operaciones:
- `current`: lectura actual de tags usando payload `{"paths": [...]}`
- `history`: consultas históricas alineadas con parámetros reales de `system.tag.queryTagHistory`
- `request`: request HTTP genérico para endpoints custom no estándar

Incluye:
- `record_path` configurable
- normalización de múltiples shapes JSON (`results`, `records`, `data.results`, `rows`, `tags`, etc.)
- mapeo de campos razonables como `fullPath -> path`, `tagPath -> path`, `t_stamp -> timestamp`
- enriquecimiento de registros con `display_path`, `name`, `node_type`, `value_type` y hints básicos de trazabilidad
- metadata útil para runtime (`requested_path_count`, preview de paths pedidos y metadatos simples del payload remoto)
- `dry_run` con preview sanitizado del request

### discover()
- devuelve siempre resumen honesto de configuración/capacidades
- incluye `endpoint_summary` para dejar claro qué superficies quedaron configuradas
- si existe browse endpoint y conexión real, intenta browse remoto con payload compatible con wrappers típicos de `system.tag.browse`
- soporta `discover_root_path`, `discover_filter`, `discover_recursive`, `discover_max_results`, `discover_preview_limit`

### Hardening y operación
- retries con backoff sobre timeouts/connection errors/HTTP transitorio
- mapeo estructurado de errores:
  - `auth_error`
  - `rate_limit`
  - `permanent_connection_error`
  - `transient_connection_error`
  - `read_error`
  - `config_error`
  - `not_connected`
- redacción de secretos en logs y previews
- soporte de `verify_tls`
- validación estricta de tipos y configuración

## Configuración mínima
```json
{
  "base_url": "https://ignition-gateway.local:8043",
  "project": "trim_api",
  "auth_mode": "basic",
  "username": "env:IGNITION_USERNAME",
  "password": "env:IGNITION_PASSWORD"
}
```

## Ejemplos de lectura
### Actual
```json
{
  "operation": "current",
  "paths": [
    "[default]Plant/Line1/Speed",
    "[default]Plant/Line1/State"
  ]
}
```

### Histórico
```json
{
  "operation": "history",
  "paths": ["[default]Plant/Line1/Speed"],
  "start_date": "2026-04-19T00:00:00Z",
  "end_date": "2026-04-19T01:00:00Z",
  "return_size": 60,
  "aggregation_mode": "Average"
}
```

### Request custom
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

## Ejemplo de wrapper Web Dev esperado
Una implementación razonable dentro de Ignition podría exponer:
- `POST /api/v1/tags/read` → usa `system.tag.readBlocking`
- `POST /api/v1/tags/browse` → usa `system.tag.browse`
- `POST /api/v1/tags/history` → usa `system.tag.queryTagHistory`
- `GET /api/v1/health` → devuelve estado JSON del recurso/proyecto

## Estado de madurez real
**implemented-v2**.

Eso significa:
- implementación local seria y útil
- configuración, `dry_run`, tests y manejo de errores completados
- documentación fuerte y honesta
- pero todavía **sin validación contra un gateway/proyecto Ignition real**

## Qué sigue pendiente solo por entorno real
- probar against un gateway Ignition real accesible por red
- validar credenciales/roles/permisos reales
- confirmar el shape exacto del JSON expuesto por el proyecto Web Dev real
- verificar historian/tag providers reales del cliente
- evidenciar browse/read/history end-to-end para promover a `lab-tested` o superior

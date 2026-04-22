# ignition_tag_historian

- Category: scada
- Status: implemented-v2
- Auth: credentials / bearer / session-cookie over HTTP
- Recommended library: requests

## Propósito
Conector para **Ignition Tag Historian** desde fuera del gateway, usando la vía realista para este repo: **HTTP(S) hacia Web Dev o endpoints custom publicados en Ignition**.

No intenta llamar APIs Java internas del gateway ni depender de un módulo nativo dentro de Ignition. Para un cliente externo como Trim, la superficie práctica es:
- `system.tag.readBlocking(...)` envuelto en un endpoint HTTP
- `system.tag.browse(...)` envuelto en un endpoint HTTP
- `system.tag.queryTagHistory(...)` envuelto en un endpoint HTTP

## Qué investigué y conclusión de diseño
### Hallazgos
1. El módulo **Web Dev** de Ignition permite publicar recursos HTTP bajo `/system/webdev/<project>/...`.
2. `system.tag.readBlocking` devuelve qualified values útiles para lectura actual.
3. `system.tag.browse` permite discovery remoto si el proyecto expone un wrapper.
4. `system.tag.queryTagHistory` cubre el caso historian real, pero devuelve dataset/tablas que normalmente hay que serializar a JSON en el wrapper.
5. No existe una REST API universal oficial y homogénea para todos los gateways Ignition que exponga tags + historian tal cual a clientes externos.

### Decisión
La estrategia más razonable para este repo es **Python + requests + integración HTTP configurable**, con modo recomendado `integration_mode=webdev` y alternativa `custom_http`.

## Variantes cubiertas
### Sí cubiertas
- Ignition 8.x con **Web Dev** publicando endpoints JSON.
- Gateways con **endpoint custom HTTP** ya existente, aunque no siga exactamente el esquema sugerido.
- Endpoints historian que devuelvan JSON en cualquiera de estas formas:
  - `{"results": [...]}`
  - `{"records": [...]}`
  - `{"rows": [...]}`
  - `{"data": {"rows": [...]}}`
  - dataset serializado como `{"columns": [...], "rows": [[...], ...]}`
  - lista JSON directa `[{...}, {...}]`
- Auth `none`, `basic`, `bearer`, `session`

### No cubiertas directamente
- SDK Java/module development dentro de Ignition
- acceso directo al historian DB schema por JDBC/SQL
- publicación automática del proyecto Web Dev dentro del gateway
- administración del gateway, módulos, proyectos o permisos
- escrituras/backfill al historian

## Runtime elegido
**Python + requests**.

Motivos:
- ya está alineado con el core de Trim
- sencillo de mockear/testear localmente
- adecuado para el surface remoto real de Ignition
- menor complejidad que Java/SDK interno para un conector externo

## Configuración mínima recomendada
```json
{
  "base_url": "https://ignition-gateway.local:8043",
  "project": "trim_api",
  "auth_mode": "basic",
  "username": "env:IGNITION_USERNAME",
  "password": "env:IGNITION_PASSWORD"
}
```

## Endpoints por defecto en modo Web Dev
- gateway health: `/StatusPing`
- base Web Dev: `/system/webdev/{project}`
- API prefix: `/api/v1`
- current read: `/tags/read`
- browse: `/tags/browse`
- history: `/tags/history`
- project health: `/health`

Resultado típico:
- `https://host:8043/StatusPing`
- `https://host:8043/system/webdev/trim_api/api/v1/tags/read`
- `https://host:8043/system/webdev/trim_api/api/v1/tags/browse`
- `https://host:8043/system/webdev/trim_api/api/v1/tags/history`

## Operaciones implementadas
### connect()
- validación robusta de config
- soporte `base_url` o `host` + `port` + `use_tls`
- auth `none/basic/bearer/session`
- preflight opcional contra `/StatusPing`
- `dry_run`

### test()
- chequea reachability del gateway
- chequea health del recurso Web Dev si está configurado
- devuelve muestra útil del endpoint

### read()
#### `operation=current`
```json
{
  "operation": "current",
  "paths": [
    "[default]Plant/Line1/Speed"
  ]
}
```

#### `operation=history`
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

Parámetros historian soportados además:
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

#### `operation=request`
Permite llamar un endpoint custom directamente.

### discover()
- reporta configuración y limitaciones honestamente
- usa el browse endpoint si existe
- soporta filtros/root path/preview limit

## Ejemplo de wrapper esperado en Ignition
### `/api/v1/tags/read`
Wrapper de `system.tag.readBlocking(paths)`

### `/api/v1/tags/browse`
Wrapper de `system.tag.browse(path, filter)`

### `/api/v1/tags/history`
Wrapper de `system.tag.queryTagHistory(...)`, serializando el dataset a JSON

### `/api/v1/health`
Estado simple del proyecto/recurso

## Respuestas historian cubiertas
El conector acepta tanto wrappers “ya normalizados” como datasets serializados.

Ejemplo ya normalizado:
```json
{
  "rows": [
    {"t_stamp": "2026-04-19T00:00:00Z", "value": 10.0},
    {"t_stamp": "2026-04-19T00:01:00Z", "value": 11.0}
  ]
}
```

Ejemplo dataset serializado:
```json
{
  "columns": ["t_stamp", "value", "quality"],
  "rows": [
    ["2026-04-19T00:00:00Z", 10.0, "Good"],
    ["2026-04-19T00:01:00Z", 11.0, "Good"]
  ]
}
```

## Hardening aplicado
- retries con backoff
- mapeo estructurado de 401/403/404/429/5xx/TLS/timeouts
- sanitización de secretos en logs y previews
- validación fuerte de config/query
- `record_path` configurable
- `verify_tls` configurable

## Pruebas locales recomendadas
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector ignition_tag_historian --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector ignition_tag_historian --dry-run --read --query-json '{"operation":"history","paths":["[default]Plant/Line1/Speed"],"range_hours":1}'
```

## Qué queda pendiente solo por entorno real
- gateway Ignition real
- credenciales/roles reales
- proyecto Web Dev o endpoint custom real
- tags/historian reales
- shape exacto del JSON real del wrapper del cliente

## Hardening runtime-facing añadido
- metadata/source explícitos como `product=ignition_tag_historian` y `historian_mode=true`
- endpoints historian/browse visibles en `read()` y `test()` para mejor trazabilidad operacional
- `discover()` añade notas específicas del alias historian y ejemplos dry-run centrados en history/current
- sin fingir validación de campo: la deuda real sigue siendo solo gateway/proyecto/auth/historian reales

## Madurez real
**implemented-locally-hardened**

A nivel local está completo y usable. Lo único pendiente para elevar confianza es validación end-to-end contra un gateway Ignition real con historian expuesto.

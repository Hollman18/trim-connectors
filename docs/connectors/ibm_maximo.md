# IBM Maximo connector

## Resumen
Conector Python para IBM Maximo / Maximo Manage basado en HTTP `requests`, orientado a consumo de endpoints REST/OSLC publicados por la instancia.

## Investigación resumida
La vía realista para este repo no es un SDK propietario sino la superficie HTTP de Maximo:
- **OSLC / published object structures** bajo rutas del estilo `/maximo/oslc/os/<object_structure>`
- **JSON API / REST** bajo rutas del estilo `/maximo/api/os/<object_structure>`
- autenticación variable según despliegue:
  - **MaxAuth** en Maximo clásico
  - **Bearer token** en despliegues con IAM / MAS / reverse proxy
  - a veces **basic auth**, **cookie de sesión** o headers personalizados

Conclusión: lo razonable para el catálogo es un cliente HTTP endurecido, no una dependencia especializada poco portable.

## Runtime elegido
- **Runtime:** Python
- **Librería:** `requests`

### Motivo
- ya existe en el stack del repo
- encaja con el patrón de otros conectores enterprise HTTP
- suficiente para Maximo mientras el tenant exponga REST/OSLC
- evita deuda de SDKs no oficiales o acoplados a una edición concreta

## Capacidades implementadas
### connect
- validación de `base_url`, `api_family`, timeouts y retries
- auth modes soportados:
  - `maxauth`
  - `basic`
  - `bearer`
  - `apikey`
  - `cookie`
  - `custom_header`
  - `none`
- preflight opcional (`connect_preflight`) con captura de `request_url`, `status_code` y headers de trazabilidad si el tenant/proxy los devuelve
- sanitización de secretos en logs

### read
Dos modos principales:

1. **`object_structure`**
   - construye URLs sobre `/maximo/oslc/os/...` o `/maximo/api/os/...`
   - soporta `select`, `where`, `saved_query`, `page_size`, `page/pageno`, `max_pages`, `lean`
   - intenta paginar por `responseInfo.nextPage`, `next`, `Link: rel=next` o `pageno`
   - infiere dominio `maintenance` para lecturas asset / work order / location / service-style sin exigir que el caller lo setee manualmente

2. **`path`**
   - permite leer un path exacto relativo o absoluto
   - útil para tenants con rutas personalizadas o publicadas fuera de los defaults
   - por defecto conserva dominio `raw`, salvo override explícito del caller

Metadata runtime-facing añadida:
- `request_url`, `resolved_url`, `record_count`, `pages_fetched`, `visited_urls`
- `response_info` cuando Maximo lo devuelve
- `identifier_fields` con pistas amigables para mapeo (`assetnum`, `wonum`, `location`, etc.)
- `trace` con headers como `x-request-id`, `x-correlation-id` o `traceparent` si aparecen
- `entity_hint` best-effort derivado del object structure/path

### test
- en `dry_run` valida configuración y devuelve preview
- en real:
  - usa `test_path` si fue configurado
  - si no, intenta una lectura mínima del object structure por defecto o `mxapiasset`
- si hubo `connect_preflight`, expone también el bloque `preflight` en metadata para facilitar troubleshooting runtime

### discover
- devuelve perfiles configurados
- declara capacidades reales del conector
- informa `configured_defaults` cuando todavía no hay conexión viva
- consulta `discovery_paths` si están definidos
- intenta muestrear `discover_object_structures`
- agrega `trace` y `entity_hint` cuando puede
- es **best-effort**, no inventario universal garantizado

## Config recomendada
```json
{
  "base_url": "https://maximo.example.com",
  "auth_mode": "maxauth",
  "username": "mxint",
  "password": "secret",
  "api_family": "oslc",
  "default_object_structure": "mxapiasset",
  "page_size": 100,
  "max_pages": 10,
  "lean": true
}
```

## Ejemplos
### Assets
```json
{
  "mode": "object_structure",
  "object_structure": "mxapiasset",
  "select": "assetnum,description,status,siteid",
  "where": "siteid=\"BEDFORD\""
}
```

### Work orders
```json
{
  "mode": "object_structure",
  "object_structure": "mxapiwo",
  "select": "wonum,description,status,siteid,assetnum,location",
  "where": "status=\"APPR\""
}
```

### Exact path
```json
{
  "mode": "path",
  "path": "/maximo/oslc/os/mxapiwo?lean=1&oslc.pageSize=1"
}
```

## Riesgos / límites reales
- Maximo cambia bastante por versión, edición y customización del tenant.
- No todos los tenants publican los mismos object structures.
- `mxapiasset`, `mxapiwo`, `mxapilocation` son defaults razonables para laboratorio, no garantía universal.
- MAS/IAM real puede requerir obtener el token fuera del conector.
- Sin instancia real no se puede confirmar:
  - rutas exactas habilitadas
  - permisos del usuario técnico
  - filtros soportados
  - campos expuestos

## Estado de madurez honesto
**implemented-v2 local**

Qué significa aquí:
- implementación funcional local
- tests unitarios útiles
- errores/retries/logging endurecidos
- documentación coherente
- falta evidencia contra tenant Maximo real

## Pendiente solo por entorno real
- URL/base path exactos del tenant
- credenciales / token / cookies reales
- permisos reales del usuario técnico
- validación de object structures y endpoints concretos publicados por ese tenant

# ibm_maximo

- Category: cmms
- Status: implemented-v2-hardened
- Auth: oauth2 primary, plus maxauth/basic/apikey/cookie/custom-header
- Recommended library: requests

## Purpose
Connector HTTP para IBM Maximo / Maximo Manage orientado a lecturas seguras sobre endpoints REST/OSLC publicados por el tenant.

## Runtime decision
Se implementa en **Python + requests** porque la vía realista y más portable para Maximo en este repo es consumir HTTP/JSON/OSLC sin depender de un SDK oficial pesado o de bindings específicos de vendor. Maximo expone superficies REST publicadas por configuración del tenant, así que un cliente HTTP endurecido es la opción más razonable para este catálogo.

## Qué soporta
- `connect()` con validación robusta de config
- `connect_preflight` opcional con captura de estado/traza (`request_url`, `status_code`, `x-request-id`/`traceparent` si existen)
- `test()` con dry-run y prueba real por `test_path` o object structure
- `read()` en dos modos:
  - `object_structure`: `/maximo/oslc/os/{object_structure}` o `/maximo/api/os/{object_structure}`
  - `path`: path exacto relativo o URL absoluta para tenants con rutas no estándar
- metadata runtime-friendly en lecturas: `request_url`, `resolved_url`, `record_count`, `pages_fetched`, `visited_urls`, `response_info`, `identifier_fields`, `entity_hint`, `trace`
- inferencia best-effort de dominio `maintenance` para assets / work orders / locations / service-style object structures; `path` sigue siendo `raw` por defecto
- `discover()` basado en:
  - paths configurados (`discovery_paths`)
  - muestreo de object structures conocidas (`discover_object_structures`)
  - perfiles reutilizables
  - defaults configurados aunque todavía no haya conexión viva
- retries, logging estructurado, redacción de secretos y manejo de errores consistente con el repo

## Vía de integración elegida
La implementación asume como ruta principal una de estas familias:

1. **OSLC**: `https://<host>/maximo/oslc/os/<object_structure>`
2. **JSON API / REST**: `https://<host>/maximo/api/os/<object_structure>`
3. **Raw path override**: `mode=path` para rutas exactas específicas del tenant

Esto evita claims falsos: en Maximo real la publicación de object structures, aliases, permisos y paths puede variar por versión, industria, MAS vs Maximo clásico y personalización local.

## Auth soportada
- `maxauth` → header `maxauth` con `base64(username:password)`
- `basic` → HTTP Basic Auth
- `bearer` → `Authorization: Bearer <token>`
- `apikey` → header configurable, por defecto `apikey`
- `cookie` → `session_cookie`, `cookie` o `cookies`
- `custom_header` → header arbitrario
- `none` → solo para laboratorio/proxy ya autenticado

## Config mínima recomendada
### Maximo clásico con MaxAuth
```json
{
  "base_url": "https://maximo.example.com",
  "auth_mode": "maxauth",
  "username": "mxint",
  "password": "secret",
  "api_family": "oslc",
  "default_object_structure": "mxapiasset"
}
```

### MAS / reverse proxy con bearer token
```json
{
  "base_url": "https://manage.example.com",
  "auth_mode": "bearer",
  "access_token": "env:MAXIMO_TOKEN",
  "api_family": "oslc",
  "default_object_structure": "mxapiwo"
}
```

## Ejemplos de lectura
### Leer assets
```json
{
  "mode": "object_structure",
  "object_structure": "mxapiasset",
  "select": "assetnum,description,status,siteid",
  "where": "siteid=\"BEDFORD\"",
  "page_size": 100,
  "max_pages": 3,
  "lean": true
}
```

### Leer work orders con perfil
```json
{
  "profile": "work_orders",
  "where": "status=\"APPR\""
}
```

### Leer una ruta exacta del tenant
```json
{
  "mode": "path",
  "path": "/maximo/oslc/os/mxapiwo?lean=1&oslc.pageSize=1"
}
```

## Discovery
`discover()` no promete inventariar mágicamente todo Maximo. Hace lo siguiente:
- devuelve perfiles configurados
- informa capacidades soportadas
- si hay conexión real, consulta `discovery_paths`
- intenta muestrear `discover_object_structures`

Si el tenant no publica `/os`, no expone metadatos o restringe permisos, discovery devolverá solo lo que el entorno realmente permita.

## Limitaciones honestas
- No descubre automáticamente todos los object structures de todos los tenants Maximo.
- No garantiza que `mxapiasset`, `mxapiwo` o `mxapilocation` existan en la instancia real.
- No implementa escritura/mutación.
- No resuelve OAuth interactivo ni login específico de IAM MAS; para eso se espera token ya emitido o header/cookie válido.

## Notas
- `dry_run` genera previews locales sin tocar una instancia real.
- Usar `mode=path` es la válvula de escape para tenants con endpoints personalizados.
- El envelope de salida respeta el contrato común JSON del repo.

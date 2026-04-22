# Node-RED Admin API

## Qué investigué
Investigación enfocada en el **Node-RED Admin HTTP API** oficial y en cómo separarlo correctamente de los endpoints HTTP publicados por flows.

### Hallazgos clave
1. **Admin API oficial**
   Node-RED expone endpoints administrativos documentados como:
   - `GET /auth/login`
   - `POST /auth/token`
   - `POST /auth/revoke`
   - `GET /settings`
   - `GET /diagnostics`
   - `GET /flows`
   - `GET /flows/state`
   - `GET /flow/:id`
   - `GET /nodes`
   - `GET /nodes/:module`
   - `GET /nodes/:module/:set`

2. **Autenticación real**
   Cuando `adminAuth` está activo con credenciales, el patrón real es:
   - consultar `GET /auth/login`
   - intercambiar `username/password` en `POST /auth/token`
   - usar `Authorization: Bearer <token>` en llamadas posteriores

3. **`GET /flows` tiene versionado de API**
   Node-RED soporta `Node-RED-API-Version`; en `v2` la respuesta incluye `rev` y `flows`.
   Por eso el conector fija `api_version=v2` por defecto pero permite `v1`.

4. **Separación de superficies**
   Los endpoints HTTP expuestos por nodos `http in`/`http response` **no son el Admin API**.
   Son rutas definidas por cada flujo y pueden tener auth, payloads y semántica totalmente distintas.

### Decisión de alcance para este repo
**`node_red_api` cubre exclusivamente el Node-RED Admin HTTP API.**

No cubre endpoints HTTP publicados por flows. Esa superficie debe quedar en **`node_red_flow_api`**.

## Runtime elegido
**Python + requests**.

### Por qué
- el repo ya está orientado a conectores Python
- el Admin API es HTTP puro; no hace falta SDK especial
- encaja con el sistema común de retries, errores, tests y payload schema
- simplifica mocking local y validación sin runtime real

## Qué implementa este conector

### connect()
- soporta `base_url` o `host` + `port` + `use_tls`
- soporta `admin_root` configurable
- soporta auth modes:
  - `none`
  - `credentials`
  - `bearer`
  - `basic`
  - `auto`
- en `credentials`, intercambia credenciales en `POST /auth/token`
- preflight opcional a:
  - `GET /auth/login`
  - `GET /settings`
- soporta `dry_run`
- valida timeouts, retry policy, TLS y versión de API

### test()
- en vivo: consulta `GET /auth/login` y `GET /settings`
- devuelve versión del runtime, `httpNodeRoot`, `admin_root`, `api_version` y un `preflight_summary` utilizable por capas runtime-facing
- en `dry_run`: devuelve configuración validada sin red

### read()
Soporta operaciones:
- `auth_login`
- `settings`
- `diagnostics`
- `flows`
- `flow`
- `flow_state`
- `nodes`
- `module`
- `module_set`
- `request` (request genérico al admin API)

Además normaliza campos útiles para mapping/runtime, por ejemplo:
- `flow_id`, `tab_id`, `flow_kind`, `node_type`, `is_config_node`
- `module_id`, `module`, `module_enabled`
- metadata con `api_version`, `rev` y otros metadatos simples del payload

### discover()
Devuelve:
- configuración y alcance del conector
- recordatorio explícito de que **no cubre flow endpoints**
- auth scheme
- resumen de settings con `runtime_summary`
- preview de módulos instalados con conteo de módulos
- preview de flows y `rev` cuando aplica

### Hardening implementado
- retries con backoff para timeouts/errores transitorios
- mapeo estructurado de errores HTTP y de auth
- redacción de secretos en logs y previews
- `verify_tls`
- `discover_preview_limit`
- request preview sanitizado en `dry_run`

## Configuración mínima
```json
{
  "base_url": "http://node-red.local:1880",
  "auth_mode": "credentials",
  "username": "env:NODERED_USERNAME",
  "password": "env:NODERED_PASSWORD"
}
```

## Configuración alternativa con token ya emitido
```json
{
  "base_url": "https://node-red.example.com",
  "auth_mode": "bearer",
  "access_token": "env:NODERED_ACCESS_TOKEN"
}
```

## Ejemplos de lectura

### Runtime settings
```json
{
  "operation": "settings"
}
```

### Inventario de flows
```json
{
  "operation": "flows"
}
```

### Flow individual
```json
{
  "operation": "flow",
  "flow_id": "396c2376.c693dc"
}
```

### Node modules instalados
```json
{
  "operation": "nodes"
}
```

### Request genérico a admin API
```json
{
  "operation": "request",
  "method": "GET",
  "path": "/nodes/node-red/function"
}
```

## Qué NO cubre
- endpoints `http in` publicados por flows
- lógica de negocio custom de un flujo concreto
- despliegues write/delete/install en runtime real
- permisos reales del target

## Estado de madurez real
**implemented-v2**.

Eso significa:
- implementación local fuerte y coherente
- config robusta
- auth/token flow modelado
- read/test/discover funcionales a nivel local
- tests unitarios sobre rutas principales y errores

Pero todavía depende de entorno real para:
- instancia Node-RED accesible
- `adminAuth` real y permisos efectivos
- módulos y flows reales del target
- validación end-to-end contra un runtime real

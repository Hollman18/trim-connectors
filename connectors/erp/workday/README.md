# Workday

## Resumen
Conector ERP/HR para **Workday** implementado de forma **REST-first** sobre HTTPS con soporte para:
- autenticación **OAuth 2.0** (`access_token` reutilizado o `client_credentials`)
- lecturas de **colecciones** y **recursos individuales**
- lecturas de **custom paths** y **report-style endpoints**
- `test`, `discover`, perfiles reutilizables, paginación, retries, logging y `dry_run`

## Qué se investigó
### 1) Vías reales de integración en Workday
Workday expone dos familias grandes de integración:
- **REST APIs** modernas, tenant-specific, orientadas a dominios concretos
- **SOAP / Workday Web Services** históricas, amplias y todavía relevantes en algunos escenarios

### 2) Decisión de implementación para este repo
Para este repo, la vía más razonable es **REST** y no SOAP.

Motivos:
- el repo ya tiene patrón fuerte de conectores HTTP/JSON con `requests`
- permite pruebas locales serias con mocks sin necesitar WSDLs ni generación de clientes SOAP
- reduce complejidad operativa y de dependencias
- encaja mejor con `connect`, `test`, `read`, `discover`, perfiles y `dry_run`

### 3) Autenticación realista
La ruta más mantenible y realista localmente es **OAuth 2.0**:
- `access_token` ya emitido
- `client_credentials` contra token endpoint configurable

No se afirma que un único endpoint/token path valga para todos los tenants sin validar entorno real. Por eso `token_url` y `api_base_url` siguen siendo configurables.

### 4) Discovery realista
En Workday no conviene fingir un discovery universal de todos los objetos del tenant. Lo realista es:
- discovery por **paths configurados**
- discovery por **profiles** conocidos
- lectura/sumario de payloads reales cuando el tenant los expone

## Runtime elegido y por qué
### Runtime
**Python**

### Librería principal
**requests**

### Por qué
- ya está alineado con el resto del repo
- suficiente para OAuth2 bearer + HTTP robusto
- fácil de mockear en tests unitarios
- evita añadir dependencia SOAP sin necesidad

## Auth soportada
### `auth_mode=access_token`
Usa un bearer token ya emitido.

### `auth_mode=client_credentials`
Obtiene token OAuth2 desde `token_url` usando `client_id` + `client_secret`.

## Operaciones implementadas
### `connect`
- resuelve `env:VAR` en config anidada
- normaliza `host`, `tenant`, `api_base_url`, `token_url`
- valida auth mode
- crea `requests.Session`
- configura retries, TLS, timeouts y headers
- permite `connect_preflight` opcional

### `test`
- si hay `test_path` o `resource_path`, hace request real contra ese path
- si no hay path concreto, devuelve `configured/configuration_only` en vez de inventar una validación falsa

### `read`
Soporta:
- `mode=collection`
- `mode=resource`
- `mode=report`
- `mode=path`

Y además:
- `limit` / `offset`
- `max_pages`
- `record_path`
- perfiles reutilizables
- `dry_run` con preview saneada del request

### `discover`
- lista perfiles configurados
- si `discover_paths` existe, hace GET real a esos recursos y resume records/campos
- si no existe, devuelve limitación explícita en vez de afirmar discovery universal

## Manejo de errores
Mapeo principal:
- `400/401/403` → `auth_error`
- `404` → `read_error`
- `429` → `rate_limit`
- `408/425/5xx` → `transient_connection_error`
- otros `4xx` → `permanent_connection_error`

Además:
- logs estructurados
- redacción de tokens/headers sensibles
- retries sobre errores transitorios

## Configuración mínima recomendada
### Access token
```json
{
  "host": "https://impl.workday.com",
  "tenant": "my_tenant",
  "auth_mode": "access_token",
  "access_token": "env:WORKDAY_ACCESS_TOKEN",
  "resource_path": "workers",
  "record_path": "data"
}
```

### Client credentials
```json
{
  "host": "https://impl.workday.com",
  "tenant": "my_tenant",
  "auth_mode": "client_credentials",
  "client_id": "env:WORKDAY_CLIENT_ID",
  "client_secret": "env:WORKDAY_CLIENT_SECRET",
  "token_url": "https://impl.workday.com/ccx/oauth2/my_tenant/token",
  "resource_path": "workers",
  "record_path": "data"
}
```

## Ejemplos
### Leer colección
```python
connector.read({
  "mode": "collection",
  "resource_path": "workers",
  "record_path": "data",
  "limit": 100
})
```

### Leer recurso por id
```python
connector.read({
  "mode": "resource",
  "resource_path": "workers",
  "id": "12345"
})
```

### Leer custom path
```python
connector.read({
  "mode": "path",
  "path": "/ccx/api/v1/my_tenant/custom-domain/example",
  "record_path": "data"
})
```

### Descubrir paths configurados
```python
connector.discover()
```

## Qué no se está claiming falsamente
Este conector **no** afirma que:
- `workers` exista en todos los tenants
- el token endpoint sea universal sin override
- todos los tenants tengan mismos scopes/permisos
- REST cubra automáticamente todos los objetos que SOAP podría cubrir

## Pendiente solo por entorno real
Lo único pendiente al final es:
- tenant real
- credenciales reales
- scopes/permisos reales
- endpoints/objetos reales habilitados en ese tenant

## Estado final de madurez
**Madurez local real:** alta.

Conector localmente implementado, con tests unitarios útiles y comportamiento honesto respecto a las incertidumbres reales de Workday en producción.

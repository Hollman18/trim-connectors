# Workday

## Resumen
Conector localmente implementado para **Workday** con enfoque **REST-first** y autenticación **OAuth 2.0**.

## Investigación y decisión técnica
Se evaluaron dos vías reales de integración:
- **REST**: mejor encaje con el modelo actual del repo, payloads JSON, pruebas locales con mocks y menor complejidad operativa.
- **SOAP**: sigue siendo relevante en Workday, pero añade complejidad de WSDLs/generación de cliente y no es la mejor primera implementación para este repositorio.

### Decisión
Se eligió **REST + OAuth2** como camino principal.

## Runtime y librerías
- **Runtime:** Python
- **Librería principal:** `requests`

Razones:
- coherencia con el resto del repo
- sin dependencia SOAP adicional
- fácil de mockear y endurecer con retries, logs y sanitización

## Auth soportada
- `access_token`
- `client_credentials`

## Capacidades implementadas
- `connect`
- `test`
- `read`
- `discover`
- perfiles (`profiles`)
- `dry_run`
- paginación `offset/limit`
- paginación por `next`
- retries sobre transitorios
- sanitización de secretos en logs
- paths configurables por tenant

## Operaciones de lectura
- `mode=collection`
- `mode=resource`
- `mode=report`
- `mode=path`

## Descubrimiento
El discovery es **honesto y configurable**:
- lista perfiles conocidos
- inspecciona `discover_paths` si fueron configurados
- no inventa catálogo universal de objetos Workday

## Config mínima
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

## Limitaciones reales declaradas
Queda pendiente exclusivamente lo dependiente de entorno real:
- tenant real
- credenciales reales
- scopes/permisos reales
- endpoints/objetos reales habilitados

## Estado de madurez
**implemented-locally-hardened / local-ready**

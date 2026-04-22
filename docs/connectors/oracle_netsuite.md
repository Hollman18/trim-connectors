# Oracle NetSuite

## Resumen
Conector ERP para **Oracle NetSuite** implementado sobre **SuiteTalk REST Web Services** con soporte para:
- lectura de records REST
- ejecución de **SuiteQL**
- descubrimiento del **metadata catalog**
- autenticación **OAuth 2.0** y **TBA/OAuth 1.0a**

## Qué se investigó
### 1) SuiteTalk REST Web Services
Oracle documenta que REST Web Services es el canal REST moderno de SuiteTalk y soporta CRUD, metadata y query.

### 2) SuiteQL por REST
Oracle documenta que SuiteQL se ejecuta con `POST /services/rest/query/v1/suiteql`, mandando `{ "q": "..." }`, usando `limit` y `offset`, y con `Prefer: transient`.

### 3) Metadata catalog
Oracle documenta que el REST API tiene un esquema dinámico descrito por el **metadata catalog**, útil para descubrir record types, fields y operaciones soportadas.

### 4) Autenticación real
Oracle indica que:
- REST Web Services **no soporta** login por usuario/contraseña simple
- soporta **OAuth 2.0** y **TBA**
- **OAuth 2.0 es el método preferido**
- TBA sigue siendo importante para integraciones existentes

### 5) Decisión práctica para este repo
La mejor ruta para este repo es:
1. **REST + SuiteQL** como transporte principal
2. **Python** como runtime
3. **requests + oauthlib** como librerías base

Razones:
- ya están disponibles localmente
- no requieren incorporar SDK propietario
- permiten testeo local completo con mocks
- cubren las necesidades de `connect`, `test`, `read` y `discover`

## Runtime elegido y por qué
### Runtime
**Python**

### Librerías
- **requests** → manejo HTTP/sesiones
- **oauthlib** → firma OAuth 1.0/TBA con HMAC-SHA256

### Por qué no otra cosa
- `requests_oauthlib` no está instalado en el entorno
- no hacía falta meter una dependencia extra para algo que `oauthlib` ya cubre
- no existe en este repo un SDK oficial NetSuite preferible frente a REST puro

## Auth soportada
### OAuth 2.0
Dos formas:
- `access_token` ya emitido
- obtención de token por `client_credentials` a `oauth2_token_url`

### TBA / OAuth 1.0a
Se firma cada request con:
- `consumer_key`
- `consumer_secret`
- `token_key`
- `token_secret`
- `realm` / `account_id`

La firma se hace con **HMAC-SHA256**, alineado con la documentación actual de Oracle.

## Operaciones implementadas
### connect
- resuelve env vars anidadas (`env:VAR`)
- normaliza `account_id`/`base_url`
- valida auth
- crea `requests.Session`
- configura retries, timeouts, TLS y headers

### test
Hace un request al `metadata-catalog` para validar que el conector realmente puede hablar con NetSuite.

### read
Soporta dos modos y devuelve metadata runtime-facing útil (`pages_fetched`, `record_count`, `page_summaries` y preview sanitizado del request efectivo):

#### A) `mode=rest`
- `path` o `endpoint`
- `record_type` + `id`
- filtros/params REST
- paginación por `hasMore` + `links.next`

#### B) `mode=suiteql`
- POST a SuiteQL
- cuerpo `{ "q": "..." }`
- `limit`, `offset`, `max_pages`

### discover
- lista perfiles configurados
- recupera `metadata-catalog`
- opcionalmente esquemas de tipos concretos vía `discover_record_types`

## Manejo de errores
Mapeo principal:
- `401/403` → `auth_error`
- `404` → `read_error`
- `409/422` → `permanent_connection_error`
- `429` → `rate_limit`
- `5xx`, `408`, `425`, `502`, `503`, `504` → `transient_connection_error`

Además:
- logs estructurados
- redacción de `Authorization`, tokens, secretos, cookies y claves
- retry policy reutilizando la infraestructura común del repo

## Configuración mínima recomendada
### OAuth 2.0
```json
{
  "account_id": "123456_SB1",
  "auth_mode": "oauth2",
  "client_id": "env:NETSUITE_CLIENT_ID",
  "client_secret": "env:NETSUITE_CLIENT_SECRET",
  "scope": "rest_webservices"
}
```

### TBA
```json
{
  "account_id": "123456_SB1",
  "auth_mode": "tba",
  "consumer_key": "env:NETSUITE_CONSUMER_KEY",
  "consumer_secret": "env:NETSUITE_CONSUMER_SECRET",
  "token_key": "env:NETSUITE_TOKEN_KEY",
  "token_secret": "env:NETSUITE_TOKEN_SECRET",
  "realm": "123456_SB1"
}
```

## Ejemplos
### Listar customers
```python
connector.read({
  "mode": "rest",
  "record_type": "customer",
  "limit": 100
})
```

### Leer un customer por id
```python
connector.read({
  "mode": "rest",
  "record_type": "customer",
  "id": "107"
})
```

### Ejecutar SuiteQL
```python
connector.read({
  "mode": "suiteql",
  "suiteql": "SELECT id, entityid, email FROM customer ORDER BY id",
  "limit": 50,
  "offset": 0
})
```

## Pendiente solo por entorno real
Lo único que no puede cerrarse localmente es:
- cuenta NetSuite real
- integration record real
- client credentials / token credentials reales
- scopes y permisos reales
- record types y customizations reales del tenant
- validación final de endpoints exactos contra una cuenta NetSuite viva

## Estado final de madurez
**Madurez local real:** alta.

El conector queda materialmente implementado y testeable localmente. No está “field-proven” porque falta el tenant real, pero sí queda en estado **local-ready / implementation-complete**.

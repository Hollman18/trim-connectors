# oracle_netsuite

Conector Trim para **Oracle NetSuite** usando **SuiteTalk REST Web Services** y **SuiteQL**.

## Decisión de runtime
Se mantiene **Python** con:
- **requests** para HTTPS/session handling
- **oauthlib** para firma OAuth 1.0/TBA sin meter dependencias extra no instaladas

## Vía elegida
### Principal
**SuiteTalk REST Web Services + SuiteQL sobre HTTPS**.

Motivos:
- es la API moderna para integración de registros y consultas
- permite `read`, `test` y `discover` reales a nivel HTTP
- se prueba bien con mocks locales
- evita depender de SDKs propietarios o de un runtime raro

### Autenticación elegida
- **Preferida:** `OAuth 2.0`
- **Soporte adicional:** `TBA` / OAuth 1.0a HMAC-SHA256 para cuentas legacy/existentes

NetSuite indica que REST Web Services **no** soporta login con usuario/contraseña simple.

## Capacidades
- `connect`
- `test`
- `read`
- `discover`
- perfiles reutilizables (`profiles`)
- `dry_run`
- paginación por `links[].rel=next` y `hasMore`
- SuiteQL vía `POST /services/rest/query/v1/suiteql`
- logging con redacción de secretos
- retries sobre errores transitorios

## Ejemplo OAuth 2.0
```json
{
  "account_id": "123456_SB1",
  "auth_mode": "oauth2",
  "client_id": "env:NETSUITE_CLIENT_ID",
  "client_secret": "env:NETSUITE_CLIENT_SECRET",
  "scope": "rest_webservices"
}
```

También puedes pasar un token ya emitido:
```json
{
  "account_id": "123456_SB1",
  "auth_mode": "oauth2",
  "access_token": "env:NETSUITE_ACCESS_TOKEN"
}
```

## Ejemplo TBA / OAuth 1.0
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

## Read de registros
```python
connector.read({
  "mode": "rest",
  "record_type": "customer",
  "limit": 50
})
```

### Leer un registro concreto
```python
connector.read({
  "mode": "rest",
  "record_type": "customer",
  "id": "107"
})
```

## Read con SuiteQL
```python
connector.read({
  "mode": "suiteql",
  "suiteql": "SELECT id, entityid, email FROM customer ORDER BY id",
  "limit": 25,
  "offset": 0
})
```

NetSuite requiere normalmente el header `Prefer: transient` para SuiteQL; el conector lo añade por defecto.

## Discover
`discover()` intenta:
1. devolver perfiles configurados
2. leer el `metadata-catalog`
3. opcionalmente leer esquemas de tipos concretos si configuras `discover_record_types`

## Limitaciones honestas
- sin cuenta real no se puede validar permisos, tokens, scopes ni records exactos
- el catálogo y los esquemas dependen de la personalización real del tenant
- OAuth 2.0 real puede requerir setup exacto del integration record y scopes del tenant

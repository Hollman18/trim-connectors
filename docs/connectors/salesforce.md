# Salesforce

## Qué es
Conector Trim para **Salesforce CRM** usando la **Salesforce REST API** de forma read-only a nivel local.

## Vía de integración elegida
### API elegida
- **Salesforce REST API** (`/services/data/...`)

### Operaciones usadas
- OAuth2 token endpoint: `/services/oauth2/token`
- versiones API: `/services/data/`
- límites: `/services/data/{version}/limits`
- global describe: `/services/data/{version}/sobjects`
- object describe: `/services/data/{version}/sobjects/{Object}/describe`
- query/queryAll: `/services/data/{version}/query` y `/queryAll`
- sObject GET: `/services/data/{version}/sobjects/{Object}` y `/sobjects/{Object}/{Id}`

### Por qué es la opción correcta para este repo
- es la ruta estándar y suficientemente amplia para lectura CRM
- evita acoplarse demasiado a una librería orientada a login clásico
- permite modelar retries, clasificación de errores y sanitización con el patrón del repo
- hace más creíbles los tests locales sin tenant real

## Runtime y librería elegidos
- **Runtime:** Python
- **Librería principal:** `requests`

## Autenticación soportada
- `access_token`
- `username_password`
- `refresh_token`
- `client_credentials` (solo si el org/connected app realmente lo soporta)

## Alcance real implementado
### `connect`
- resuelve config y variables `env:`
- normaliza `login_host`, `token_url`, `instance_url`, `api_version`
- obtiene token cuando aplica
- crea `requests.Session`
- hace preflight opcional al endpoint de versiones

### `test`
- `dry_run`: confirma configuración
- real: consulta `/limits`

### `read`
- `query`: SOQL read-only con paginación por `nextRecordsUrl`
- `sobject`: lectura de colección o registro, con drop de `attributes` por defecto para facilitar mapping runtime-facing
- `describe`: global o por objeto
- `limits`: visibilidad de límites REST
- `profiles`: plantillas reutilizables para queries/sObjects/describe con overrides por llamada

### `discover`
- preview de sObjects del org
- describe opcional de objetos definidos por config
- perfiles configurados

## Riesgos y límites reales de Salesforce
- el flujo `username_password` no siempre está habilitado o permitido por políticas del org
- `client_credentials` existe pero no es una asunción universal: depende de configuración del Connected App y del tenant
- `queryAll` puede requerir permisos adecuados y devolver registros archivados/borrados
- `describe` y `sobject` dependen fuertemente de permisos del usuario/integración
- límites de API dependen de licencia, edición y uso actual del tenant

## Datos que puede leer
- Accounts
- Contacts
- Leads
- Opportunities
- Cases
- cualquier sObject accesible por REST/permissions
- metadatos básicos de objetos/campos vía describe
- límites de API vía `/limits`

## Requisitos de red y permisos
- salida HTTPS/443 al tenant Salesforce
- Connected App y flujo OAuth realmente habilitados cuando aplique
- permisos/scopes de lectura suficientes
- visibilidad a objetos/campos consultados

## Configuración mínima recomendada
### Opción más estable para integraciones backend: token ya emitido
```json
{
  "auth_mode": "access_token",
  "instance_url": "https://your-org.my.salesforce.com",
  "access_token": "env:SALESFORCE_ACCESS_TOKEN"
}
```

### Opción habitual de laboratorio: username-password flow
```json
{
  "auth_mode": "username_password",
  "login_host": "login.salesforce.com",
  "client_id": "env:SALESFORCE_CLIENT_ID",
  "client_secret": "env:SALESFORCE_CLIENT_SECRET",
  "username": "env:SALESFORCE_USERNAME",
  "password": "env:SALESFORCE_PASSWORD",
  "security_token": "env:SALESFORCE_SECURITY_TOKEN"
}
```

## Ejemplo de uso desde OpenClaw
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector salesforce --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector salesforce --dry-run --read --query-json '{"mode":"query","soql":"SELECT Id, Name FROM Account LIMIT 1"}'
```

## JSON esperado
Devuelve el schema común con `connector`, `status`, `source`, `timestamp`, `data`, `elapsed_seconds`, `error`.

Metadata runtime-facing útil:
- `request_url`
- `operation`
- `record_count`
- `pages_fetched`, `visited_urls`, `done`, `total_size` en queries
- `object`, `record_id`, `scope` en lecturas `sobject`

## Errores comunes
- `auth_error`: Connected App/secret/token inválido, user sin permiso, tenant equivocado
- `rate_limit`: límites de API o throttling
- `read_error`: objeto/endpoint no encontrado, payload no esperado
- `config_error`: configuración incompleta o SOQL inseguro/no soportado

## Honestidad técnica
Este conector queda **fuerte a nivel local** y útil para pruebas/lab, pero **no puede declararse field-tested ni production-ready sin org real**. Lo pendiente legítimo es únicamente:
- credenciales reales
- tenant real
- scopes/permisos reales
- objetos/campos reales accesibles

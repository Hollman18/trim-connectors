# Salesforce connector

Conector CRM read-only para Salesforce REST API.

## Runtime elegido
- **Python**
- **Librería principal:** `requests`

## Por qué esta vía
Para este repo la opción más razonable es usar directamente la **Salesforce REST API** en vez de depender de `simple-salesforce` como capa principal:
- encaja mejor con el patrón ya usado por varios conectores HTTP/OAuth del repo
- permite controlar bien auth, errores, retries, logging y sanitización
- facilita tests unitarios locales sin org real
- cubre lo necesario aquí: `connect`, `test`, `read`, `discover`

## Operaciones soportadas
- `connect`
- `test`
- `read`:
  - `query` / SOQL (`/query` o `/queryAll`)
  - `sobject` (`/sobjects/{Object}` y `/sobjects/{Object}/{Id}`), con `attributes` removido por defecto para facilitar mapping aguas arriba
  - `describe` (`/sobjects` global o `/sobjects/{Object}/describe`)
  - `limits` (`/limits`)
  - `profiles` reutilizables con overrides por llamada
- `discover`:
  - listado global de sObjects
  - describe opcional para objetos configurados en `discover_objects`
  - listado de perfiles configurados incluso sin llamada remota todavía

## Modos de autenticación
### 1) `access_token`
Ya tienes token e `instance_url`.

```json
{
  "auth_mode": "access_token",
  "instance_url": "https://your-org.my.salesforce.com",
  "access_token": "env:SALESFORCE_ACCESS_TOKEN"
}
```

### 2) `username_password`
OAuth 2.0 Username-Password flow. Suele requerir Connected App y, en muchos tenants, `security_token` concatenado al password.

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

### 3) `refresh_token`
Cuando ya existe refresh token válido.

```json
{
  "auth_mode": "refresh_token",
  "client_id": "env:SALESFORCE_CLIENT_ID",
  "client_secret": "env:SALESFORCE_CLIENT_SECRET",
  "refresh_token": "env:SALESFORCE_REFRESH_TOKEN"
}
```

### 4) `client_credentials`
Soportado de forma genérica porque Salesforce lo puede exponer en algunos orgs/connected apps, pero **no debe asumirse universalmente habilitado**.

```json
{
  "auth_mode": "client_credentials",
  "client_id": "env:SALESFORCE_CLIENT_ID",
  "client_secret": "env:SALESFORCE_CLIENT_SECRET",
  "instance_url": "https://your-org.my.salesforce.com"
}
```

## Configuración útil
- `api_version`: por defecto `v61.0`
- `timeout_seconds`: por defecto `30`
- `max_retries`: por defecto `3`
- `default_limit`: por defecto `100`
- `max_pages`: por defecto `10`
- `verify_tls`: por defecto `true`
- `query_all`: usa `/queryAll` para incluir registros borrados/archivados cuando Salesforce lo permita
- `profiles`: perfiles reusables de lectura
- `discover_objects`: lista de objetos para hacer describe adicional en `discover`
- `connect_preflight`: preflight al endpoint `/services/data/`

## Ejemplos de lectura
### SOQL
```json
{
  "mode": "query",
  "soql": "SELECT Id, Name FROM Account ORDER BY LastModifiedDate DESC LIMIT 5"
}
```

### SOQL con perfil
```json
{
  "profiles": {
    "recent_accounts": {
      "mode": "query",
      "soql": "SELECT Id, Name, LastModifiedDate FROM Account ORDER BY LastModifiedDate DESC LIMIT 20"
    }
  }
}
```

Luego:
```json
{
  "profile": "recent_accounts"
}
```

### Registro por ID
```json
{
  "mode": "sobject",
  "object": "Account",
  "id": "001xxxxxxxxxxxxAAA"
}
```

### Describe de objeto
```json
{
  "mode": "describe",
  "object": "Case"
}
```

### Límites REST
```json
{
  "mode": "limits"
}
```

## Guardrails importantes
- solo se permite **SOQL de lectura `SELECT`**
- se rechazan comentarios y `;`
- no se implementan escrituras locales en este conector
- errores HTTP se normalizan (`auth_error`, `rate_limit`, `read_error`, etc.)
- headers sensibles se redacted en logs/metadata

## Qué valida `test`
- en `dry_run`: que quedó configurado
- en real: consulta `/limits`

## Qué valida `discover`
- lista global de sObjects (`/sobjects`)
- `describe` por objeto para los nombres configurados en `discover_objects`

## Limitaciones reales
Lo local queda bien cubierto, pero todavía depende de entorno real para confirmar:
- tenant/org real accesible
- Connected App real
- scopes/permisos reales
- objetos/campos realmente visibles para el usuario/integración
- peculiaridades del tenant (My Domain, policies, MFA, client credentials habilitado o no)

## Pruebas rápidas
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector salesforce --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector salesforce --dry-run --read --query-json '{"mode":"query","soql":"SELECT Id, Name FROM Account LIMIT 1"}'
python3 -m unittest tests.unit.test_salesforce
```

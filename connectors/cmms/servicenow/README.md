# ServiceNow connector

Conector read-only para **ServiceNow REST Table API** con descubrimiento básico de metadatos vía `sys_db_object` y `sys_dictionary`.

## Runtime elegido
- **Python**
- **Librería principal:** `requests`

## Por qué esta vía
Para este repo, la opción más razonable es usar directamente la **REST Table API** de ServiceNow:
- encaja con el patrón HTTP/OAuth ya endurecido en el repo
- evita depender de SDKs Python no oficiales o con menor valor real para este caso
- permite soportar `basic` y `bearer/OAuth` sin acoplarse a un tenant concreto
- cubre bien el objetivo local: `connect`, `test`, `read`, `discover`, retries, logging, sanitización y tests unitarios

## Qué investigó este conector
La integración se diseñó alrededor de lo que ServiceNow expone de forma más estable y realista para lectura:
- **REST Table API**: `GET /api/now/table/{table}` y `GET /api/now/table/{table}/{sys_id}`
- parámetros estándar tipo `sysparm_query`, `sysparm_fields`, `sysparm_limit`, `sysparm_offset`, `sysparm_display_value`
- metadata/discovery usando tablas de sistema:
  - `sys_db_object` para listar tablas
  - `sys_dictionary` para describir campos
- autenticación compatible con despliegues reales:
  - `basic`
  - token bearer ya emitido
  - OAuth con intercambio en `oauth_token.do` para password / refresh / client credentials

## Operaciones soportadas
- `connect`
- `test`
- `read`
  - `table` / `record`
  - `describe` (campos vía `sys_dictionary`)
  - `tables` (tablas vía `sys_db_object`)
  - `profiles` reutilizables con overrides por llamada
  - metadata runtime-facing (`request_url`, `record_count`, `pages_fetched`, `table`, `scope`)
- `discover`
  - preview de tablas
  - describe opcional para tablas configuradas en `discover_tables`
  - listado de perfiles configurados

## Modos de autenticación
### 1) `basic`
```json
{
  "auth_mode": "basic",
  "base_url": "https://instance.service-now.com",
  "username": "env:SERVICENOW_USERNAME",
  "password": "env:SERVICENOW_PASSWORD"
}
```

### 2) `access_token`
```json
{
  "auth_mode": "access_token",
  "base_url": "https://instance.service-now.com",
  "access_token": "env:SERVICENOW_ACCESS_TOKEN"
}
```

### 3) `oauth_password`
```json
{
  "auth_mode": "oauth_password",
  "base_url": "https://instance.service-now.com",
  "client_id": "env:SERVICENOW_CLIENT_ID",
  "client_secret": "env:SERVICENOW_CLIENT_SECRET",
  "username": "env:SERVICENOW_USERNAME",
  "password": "env:SERVICENOW_PASSWORD"
}
```

### 4) `oauth_refresh`
```json
{
  "auth_mode": "oauth_refresh",
  "base_url": "https://instance.service-now.com",
  "client_id": "env:SERVICENOW_CLIENT_ID",
  "client_secret": "env:SERVICENOW_CLIENT_SECRET",
  "refresh_token": "env:SERVICENOW_REFRESH_TOKEN"
}
```

### 5) `oauth_client_credentials`
```json
{
  "auth_mode": "oauth_client_credentials",
  "base_url": "https://instance.service-now.com",
  "client_id": "env:SERVICENOW_CLIENT_ID",
  "client_secret": "env:SERVICENOW_CLIENT_SECRET"
}
```

## Configuración útil
- `timeout_seconds`: por defecto `30`
- `max_retries`: por defecto `3`
- `default_limit`: por defecto `100`
- `max_pages`: por defecto `10`
- `verify_tls`: por defecto `true`
- `headers`: headers extra
- `profiles`: perfiles reusables de lectura
- `default_table`: tabla por defecto para `read`
- `test_table`: tabla usada por `test` (por defecto `sys_user`)
- `discover_tables`: tablas para describir adicionalmente en `discover`
- `discover_table_query`: filtro para `sys_db_object`
- `discover_table_limit`: límite de tablas en `discover`
- `discover_dictionary_limit`: límite de campos por tabla descrita
- `default_display_value`: `true`, `false` o `all`
- `connect_preflight`: si `true`, hace una lectura mínima durante `connect`

## Ejemplos de lectura
### Tabla con filtro
```json
{
  "mode": "table",
  "table": "incident",
  "query": "active=true^priority=1",
  "fields": ["sys_id", "number", "short_description", "priority"],
  "limit": 50
}
```

### Registro por `sys_id`
```json
{
  "mode": "table",
  "table": "incident",
  "sys_id": "46d44a8b2f123010f8771234567890ab",
  "fields": ["sys_id", "number", "short_description", "state"]
}
```

### Describe de campos
```json
{
  "mode": "describe",
  "table": "incident"
}
```

### Listar tablas
```json
{
  "mode": "tables",
  "sysparm_query": "nameSTARTSWITHcmdb_",
  "limit": 25
}
```

### Perfil reusable
Configuración:
```json
{
  "profiles": {
    "open_incidents": {
      "mode": "table",
      "table": "incident",
      "query": "active=true",
      "fields": ["sys_id", "number", "short_description", "assigned_to"],
      "limit": 100
    }
  }
}
```

Uso:
```json
{
  "profile": "open_incidents"
}
```

## Qué valida `test`
- en `dry_run`: que quedó configurado
- en real: intenta una lectura mínima sobre `test_table`

> Importante: un `test` real puede fallar por ACL/roles de la tabla elegida aunque la autenticación sea válida. Eso no se maquilla; se devuelve como error estructurado.

## Qué valida `discover`
- preview de tablas con `sys_db_object`
- describe de tablas indicadas en `discover_tables` con `sys_dictionary`
- perfiles configurados localmente

## Guardrails y límites honestos
- este conector es **solo lectura** a nivel local
- no implementa `POST/PUT/PATCH/DELETE`
- no asume que todas las instancias permitan `basic`
- no asume que `client_credentials` esté habilitado en todos los tenants
- no asume acceso a `sys_db_object` o `sys_dictionary`; depende de ACLs/roles reales
- no inventa modelos de negocio concretos: lee tablas reales que el tenant exponga y autorice

## Pruebas rápidas
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector servicenow --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector servicenow --dry-run --read --query-json '{"mode":"table","table":"incident","limit":1}'
python3 -m unittest tests.unit.test_servicenow
```

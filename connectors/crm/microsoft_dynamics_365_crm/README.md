# microsoft_dynamics_365_crm

- Category: crm
- Status: implemented
- Auth: oauth2 (Microsoft Entra ID client credentials or pre-issued bearer token)
- Recommended library: requests + msal

## Purpose
Read Microsoft Dynamics 365 CRM / Dataverse data using the official Dataverse Web API (`/api/data/v9.2`) and Microsoft Entra OAuth2.

La ruta elegida para este repo es **Dataverse Web API + OAuth2 client credentials + `msal` + `requests`**.
No se usa SDK .NET ni bibliotecas propietarias porque el objetivo aquí es máxima implementabilidad local en Python, con superficie clara para `connect`, `test`, `read` y `discover`.

## Why this implementation path
- Dynamics 365 CRM moderno expone datos por **Dataverse Web API**.
- Para procesos backend/server-to-server, Microsoft documenta **OAuth2 con Microsoft Entra ID**.
- Para confidential clients, el scope correcto es normalmente:
  - `<environment-url>/.default`
- La Web API usa OData/JSON estándar, así que `requests` encaja muy bien con el core del repo.
- `msal` es la librería recomendada por Microsoft para autenticación moderna.

## Supported flows
- `connect`
  - valida config
  - obtiene bearer token vía MSAL o usa `access_token` ya emitido
  - crea `requests.Session` con headers OData correctos
- `test`
  - llama `WhoAmI` para validar autenticación y acceso básico al tenant
- `read`
  - lee tablas/entity sets por OData
  - soporta `entity`, `table`, `entity_set`, `endpoint`, `path` o `url`
  - soporta `$select`, `$filter`, `$orderby`, `$expand`, `$count`, `$search`, `$top`, `$skip`
  - sigue `@odata.nextLink`
- `discover`
  - inspecciona service document de `/api/data/v9.2`
  - inspecciona `EntityDefinitions`
  - opcionalmente inspecciona `Attributes` para entidades concretas en `discover_entities`

## Minimal config
```json
{
  "resource_url": "https://contoso.crm.dynamics.com",
  "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_secret": "env:D365_CRM_CLIENT_SECRET"
}
```

## Alternate config using a pre-issued token
```json
{
  "resource_url": "https://contoso.crm.dynamics.com",
  "access_token": "env:D365_CRM_ACCESS_TOKEN"
}
```

## Important tenant prerequisites
1. Existe una app registration en Microsoft Entra ID.
2. La app o service principal tiene acceso autorizado al entorno Dataverse.
3. Los permisos/scopes efectivos permiten leer la Web API.
4. El usuario de aplicación o identidad asociada tiene privilegios sobre las tablas objetivo.
5. Las tablas/campos que quieres leer existen realmente en ese tenant.

## Read examples
Dry run:
```python
connector.read({
  "entity": "accounts",
  "select": ["name", "accountnumber"],
  "top": 5,
  "dry_run": True,
})
```

Live query:
```python
connector.read({
  "entity": "accounts",
  "select": ["accountid", "name", "accountnumber"],
  "filter": "statecode eq 0",
  "orderby": "name asc",
  "top": 50,
  "max_pages": 2,
})
```

Read a specific row by OData key:
```python
connector.read({
  "entity": "accounts",
  "key": "00000000-0000-0000-0000-000000000001"
})
```

Direct endpoint form:
```python
connector.read({
  "endpoint": "/api/data/v9.2/accounts?$select=name,accountnumber&$top=10"
})
```

## Discover examples
Config:
```json
{
  "discover_entities": ["account", "contact"],
  "label_languages": ["1033"]
}
```

Behaviour:
- `service_document`: preview de entity sets disponibles
- `entity_definitions`: preview de tablas lógicas, schema name y entity set name
- `entity_attributes`: preview de campos para cada entidad pedida en `discover_entities`

## Headers and OData behavior
Las requests incluyen por defecto:
- `Accept: application/json`
- `OData-Version: 4.0`
- `OData-MaxVersion: 4.0`
- `If-None-Match: null`

Opcionalmente:
- `Prefer: odata.include-annotations="OData.Community.Display.V1.FormattedValue"`
- `Prefer: odata.maxpagesize=<n>` en lecturas específicas

## Error handling
El conector clasifica y expone errores como:
- `config_error`
- `auth_error`
- `rate_limit`
- `transient_connection_error`
- `permanent_connection_error`
- `not_connected`

También preserva `Retry-After` cuando Dataverse devuelve 429.

## Local limits and honest scope
Implementado localmente:
- autenticación OAuth2 por client credentials
- uso de bearer token preexistente
- lecturas OData reales
- descubrimiento de metadata realista
- paginación por `@odata.nextLink`
- config robusta, sanitización y logging estructurado

No se afirma localmente:
- que un tenant específico acepte la app
- que el service principal tenga permisos correctos
- que determinadas tablas/campos existan
- que un scope concreto ya esté concedido en producción

## Known real-world constraints
- La validación final depende de tenant, app registration, permisos y tablas reales.
- Algunos entornos pueden restringir metadata o ciertas tablas aunque `WhoAmI` funcione.
- El naming de lectura usa normalmente **EntitySetName** (por ejemplo `accounts`) mientras metadata trabaja con **LogicalName** (por ejemplo `account`).
- Si necesitas descubrir atributos de una tabla concreta, usa el logical name en `discover_entities`.

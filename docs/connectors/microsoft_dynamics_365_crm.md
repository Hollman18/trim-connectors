# Microsoft Dynamics 365 CRM

## Resumen
Conector para **Dataverse Web API** / **Dynamics 365 CRM** sobre HTTPS con **OAuth2 + Microsoft Entra ID**, implementado en **Python + requests + msal**.

## Capacidades runtime-facing
- `connect`, `test`, `read`, `discover`
- client credentials o `access_token` preemitido
- `WhoAmI` como test y como preflight opcional
- lecturas por `entity`, `table`, `entity_set`, `endpoint`, `path` o `url`
- query options OData (`$select`, `$filter`, `$orderby`, `$expand`, `$count`, `$search`, `$top`, `$skip`)
- paginación por `@odata.nextLink`
- `page_size` vía `Prefer: odata.maxpagesize`
- descubrimiento de `EntityDefinitions` y `Attributes`
- `profiles` reutilizables
- `dry_run`
- errores HTTP mapeados con metadatos útiles

## Semántica importante
### connect
- normaliza `resource_url`, `api_version`, scope y paths derivados
- soporta secreto de cliente o token ya emitido
- construye una `requests.Session` con headers OData correctos
- `connect_preflight: true` ejecuta `WhoAmI` durante connect para detectar wiring/auth fallidos antes del primer `read`
- conserva el último error de connect para que `test()` devuelva causa realista

### read
Acepta perfiles y consultas ad hoc.

Metadata devuelta incluye:
- `request_url`
- `query_options`
- `record_path`
- `page_size`
- trazas de paginación
- `profile` cuando aplica

### discover
Devuelve, cuando corresponde:
- `profiles`
- `service_document`
- `entity_definitions`
- `entity_attributes`
- items `*_error` si alguna parte falla sin tumbar todo el discover

## Configuración recomendada
```json
{
  "resource_url": "https://contoso.crm.dynamics.com",
  "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "client_secret": "env:D365_CRM_CLIENT_SECRET",
  "api_version": "v9.2",
  "timeout_seconds": 30,
  "max_retries": 3,
  "top": 100,
  "max_pages": 10,
  "verify_tls": true,
  "connect_preflight": false,
  "discover_entities": ["account", "contact"],
  "label_languages": ["1033"],
  "profiles": {
    "active_accounts": {
      "entity": "accounts",
      "select": ["name", "accountnumber", "statecode"],
      "filter": "statecode eq 0",
      "top": 100
    }
  }
}
```

## Ejemplos
### Dry run con profile
```python
connector.read({"profile": "active_accounts", "dry_run": True})
```

### Lectura real
```python
connector.read({
  "entity": "accounts",
  "select": ["name", "accountnumber"],
  "filter": "statecode eq 0",
  "top": 50,
  "page_size": 25
})
```

## Qué sigue pendiente solo por entorno real
- tenant real
- application user / permisos reales
- acceso a tablas objetivo
- policies del tenant
- validación final de nombres reales de `EntitySetName` y `LogicalName`

## Límite honesto
El conector no finge validación de campos de negocio ni permisos finos sin un tenant Dataverse real.

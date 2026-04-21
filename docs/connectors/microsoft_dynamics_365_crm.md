# Microsoft Dynamics 365 CRM

## Resumen ejecutivo
La vía realista para este conector es **Microsoft Dataverse Web API** sobre HTTPS, autenticada con **OAuth2 / Microsoft Entra ID**, usando **Python + `msal` + `requests`**.

Eso cubre el caso de integración backend más razonable para este repo y evita claims falsos sobre SDKs propietarios o dependencias no alineadas con el core actual.

## Ruta técnica elegida
### API objetivo
- **Dataverse Web API**
- Base típica:
  - `https://<org>.crm.dynamics.com/api/data/v9.2`

### Autenticación
- **OAuth2 confidential client / client credentials** para procesos server-to-server
- Scope típico:
  - `https://<org>.crm.dynamics.com/.default`
- Alternativamente, el conector acepta `access_token` preemitido para integración controlada o pruebas de wiring.

### Descubrimiento y metadata
- **Service document**:
  - `GET /api/data/v9.2`
- **Table definitions**:
  - `GET /api/data/v9.2/EntityDefinitions`
- **Attributes de una tabla**:
  - `GET /api/data/v9.2/EntityDefinitions(LogicalName='account')/Attributes`
- **Test de conectividad/autorización básica**:
  - `GET /api/data/v9.2/WhoAmI`

## Runtime y librerías
- **Runtime:** Python
- **HTTP:** `requests`
- **Auth:** `msal`

### Por qué esta elección
- ya encaja con el patrón dominante del repo
- fácil de testear con mocks locales
- suficiente para OData/REST de Dataverse
- `msal` es la librería moderna documentada por Microsoft para Entra ID
- evita introducir SDKs pesados o caminos menos portables

## Qué implementa el conector
### `connect`
- normaliza config
- soporta aliases de URL (`resource_url`, `environment_url`, `base_url`, `organization_url`)
- soporta:
  - `tenant_id` + `client_id` + `client_secret`
  - o `access_token` ya emitido
- construye `requests.Session`
- aplica headers OData correctos
- sanitiza secretos en logs

### `test`
- usa `WhoAmI`
- devuelve IDs básicos de organización/unidad de negocio/usuario de aplicación cuando existen
- reporta `not_connected` si no hay sesión activa

### `read`
Soporta lectura por:
- `entity`
- `table`
- `entity_set`
- `endpoint`
- `path`
- `url`

Soporta query options:
- `$select`
- `$filter`
- `$orderby`
- `$expand`
- `$count`
- `$search`
- `$top`
- `$skip`

Además:
- seguimiento de `@odata.nextLink`
- `max_pages`
- `page_size` vía header `Prefer: odata.maxpagesize=n`
- `dry_run` con preview de request final

### `discover`
Devuelve una lista de items con:
- `service_document`
- `entity_definitions`
- `entity_attributes` para entidades específicas configuradas en `discover_entities`
- items `*_error` si alguna parte falla sin romper toda la operación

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
  "discover_entities": ["account", "contact"],
  "label_languages": ["1033"]
}
```

## Errores, retries y logging
### Retries
Usa el retry policy común del repo.

### Mapeo de errores
- 401/403 → `auth_error`
- 429 → `rate_limit` y preserva `Retry-After`
- 5xx → `transient_connection_error`
- 404 → `permanent_connection_error`
- config inválida → `config_error`

### Logging
Emite eventos estructurados como:
- `d365crm.connect.success`
- `d365crm.connect.failed`
- `d365crm.read.success`
- `d365crm.test.success`
- `d365crm.discover_*`

Con redacción de secretos.

## Prerrequisitos reales fuera del alcance local
Lo único que queda pendiente por entorno real es:
- tenant real
- credenciales reales
- permisos/scopes reales
- tablas/campos reales

Más concretamente:
- app registration y secret/cert vigentes
- acceso del service principal o application user al entorno Dataverse
- privilegios sobre tablas objetivo
- confirmación de nombres reales de `EntitySetName` y `LogicalName`

## Claims que sí son honestos
Sí se puede afirmar localmente:
- el conector está implementado sobre la API correcta
- la autenticación elegida es realista para backend
- hay soporte local de connect/test/read/discover
- hay manejo de errores y paginación razonables
- hay tests unitarios útiles sin depender de tenant real

No se debe afirmar sin entorno real:
- que el tenant concreto acepte el principal
- que `account`, `contact` o cualquier otra tabla esté accesible con ese rol
- que todas las policies/restricciones del tenant estén resueltas

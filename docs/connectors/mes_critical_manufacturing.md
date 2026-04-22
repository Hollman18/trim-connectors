# Critical Manufacturing MES / Data Platform

## Qué investigué
Investigación centrada en la documentación pública de **Critical Manufacturing MES 11.3** y en qué superficie northbound es realmente integrable desde este repo sin depender de runtimes propietarios ni de una instancia viva.

### Hallazgos clave
1. **Data Platform OData v4 documentado públicamente**
   La documentación pública expone acceso OData a datasets de CM MES por `https://<host>/datamanager/odata/<root>` y `.../$metadata`.

2. **Roots/dominios de datasets conocidos**
   Se documentan al menos estos roots: `Apps`, `CDM`, `DWH`, `IotEvents`, `ODS`, `UserDefined`.

3. **Query options reales soportadas**
   El portal documenta `$select`, `$filter`, `$orderby`, `$top`, `$skip`, `$count`, `$apply`, `$query` y `parameters`.

4. **PAT para acceso externo**
   La documentación de usuarios indica creación de **Access Tokens** para llamadas externas a REST APIs; el tutorial OData indica uso de **Basic auth** colocando el access token como password.

5. **Security Portal OAuth2 real**
   La documentación pública describe `client_credentials`, `password` y `jwt-bearer` hacia:
   `POST /SecurityPortal/api/tenant/<TenantName>/oauth2/token`

6. **Integration Entries existen, pero no son la mejor superficie primaria aquí**
   Integration Entries son importantes dentro del producto, pero la documentación pública disponible para consumo externo genérico y lectura localmente testeable favorece mucho más la vía **OData/Data Platform**.

## Decisión de integración para este repo
**Elegí como ruta principal el Data Platform OData v4**.

### Por qué esta es la opción más razonable
- es la superficie pública más concreta y documentada
- encaja muy bien con el patrón HTTP/requests del repo
- permite `connect`, `test`, `read` y `discover` de forma realista
- permite dejar una implementación local muy madura sin inventar endpoints internos no documentados
- evita depender de ensamblados LBO o runtimes propietarios del ecosistema CM

## Runtime elegido
**Python + requests**.

### Por qué
- el repo está claramente orientado a conectores Python
- OData aquí se consume como HTTP estándar; no hace falta SDK propietario
- facilita mocking local, paginación, manejo de errores y pruebas unitarias
- evita dependencias pesadas o frágiles solo para hacer GET/POST sobre OData y Security Portal

## Qué implementa este conector

### connect()
- normaliza `base_url` o `host` + `port` + `use_tls`
- configura `odata_base_path` y `security_portal_base_path`
- soporta auth modes:
  - `auto`
  - `pat`
  - `basic`
  - `bearer`
  - `client_credentials`
  - `jwt_bearer`
  - `password`
  - `none`
- adquiere token desde Security Portal cuando aplica
- valida timeouts, retry policy, TLS y raíces por defecto
- soporta `profiles`

### test()
- prueba el **service document** del root por defecto
- devuelve modo de auth, path probado y preview de servicios detectados

### read()
Soporta operaciones:
- `service_document`
- `metadata`
- `dataset`
- `request` (request HTTP genérico)

Para `dataset` soporta:
- `root`
- `dataset`
- `limit` / `offset`
- OData query options:
  - `select`
  - `filter`
  - `orderby`
  - `count`
  - `apply`
  - `search`
  - `expand`
  - `parameters`
- modo `query_via_post` usando `$query`
- `record_path`
- `response_mode=json|text|binary|auto`
- paginación con `@odata.nextLink`

### discover()
Devuelve:
- capacidades soportadas
- auth modes soportados
- roots de discover configurados
- profiles disponibles
- preview por root del **service document**
- preview por root de **$metadata** con nombres de entidades detectadas

### Hardening implementado
- retries con backoff desde la base común del repo
- mapeo estructurado de errores HTTP
- `429` → `rate_limit`
- sanitización de headers/tokens/assertions en logs y dry-run previews
- soporte `verify_tls`
- preflight configurable en `connect()` contra service document / metadata / request custom
- discover parcial con `root_error` por raíz cuando una falla sin perder los resultados sanos
- metadata trazable de request (`operation`, `root`, `dataset`, `resource_path`)
- límites de paginación y discover
- `dry_run` con preview sanitizado del request

## Configuración mínima con PAT
```json
{
  "base_url": "https://mes.example.com",
  "auth_mode": "pat",
  "pat_token": "env:CM_PAT",
  "default_root": "CDM"
}
```

## Configuración con bearer ya emitido
```json
{
  "base_url": "https://mes.example.com",
  "auth_mode": "bearer",
  "access_token": "env:CM_ACCESS_TOKEN",
  "default_root": "CDM"
}
```

## Configuración con Security Portal client credentials
```json
{
  "base_url": "https://mes.example.com",
  "auth_mode": "client_credentials",
  "tenant_name": "cmf",
  "client_id": "MES",
  "client_secret": "env:CM_CLIENT_SECRET",
  "scope": "MES",
  "default_root": "CDM"
}
```

## Ejemplos de lectura

### Service document del root CDM
```json
{
  "operation": "service_document",
  "root": "CDM"
}
```

### Metadata del root CDM
```json
{
  "operation": "metadata",
  "root": "CDM"
}
```

### Leer dataset con filtro OData
```json
{
  "operation": "dataset",
  "root": "CDM",
  "dataset": "MaterialMovement",
  "select": "Enterprise_Name,Facility_Name,Material_Name,Step_Name",
  "filter": "contains(Material_Name,'Cookie')",
  "orderby": "Material_Name asc",
  "limit": 50,
  "count": true
}
```

### Request genérico
```json
{
  "operation": "request",
  "method": "GET",
  "path": "/datamanager/odata/CDM/MaterialMovement?$top=10"
}
```

## Qué NO cubre
- validación end-to-end contra una instancia CM real
- descubrimiento garantizado de datasets reales del tenant si ese tenant no existe localmente
- scopes/roles reales del entorno
- endpoints internos o privados no documentados públicamente
- assemblies propietarios como `Cmf.LightBusinessObjects.dll`
- workflows específicos de Integration Entries o DEE que requieran conocimiento de customizaciones del cliente

## Qué puede quedar pendiente solo por entorno real
- hostname real
- tenant real
- PAT/token/client secret/assertion reales
- roles/scopes/permisos reales
- datasets/roots habilitados realmente en el tenant
- validación de entidades exactas disponibles y sus nombres

## Estado de madurez real
**implemented-v2-hardened (local)**.

Eso significa:
- conector funcional a nivel local y coherente con el repo
- auth, request building, paginación, discover, errores, logging y documentación implementados
- tests unitarios útiles cubriendo rutas principales
- deuda residual limitada a entorno real de Critical Manufacturing

# SAP S/4HANA

## Resumen
Conector ERP para SAP S/4HANA con implementación **dual**:

1. **OData/REST por HTTPS** como vía principal recomendada
2. **RFC/BAPI** como vía opcional cuando el entorno real requiere esa integración y existe `pyrfc` + SAP NetWeaver RFC SDK

La decisión de diseño aquí es deliberada: para dejar el conector **100% implementado a nivel local** sin mentir sobre dependencias SAP propietarias, la ruta principal del conector es **OData**. RFC queda soportado, pero marcado con caveat operativo/licenciamiento.

## Qué se investigó

### 1) RFC/BAPI
- `pyrfc` es el binding Python clásico para SAP NW RFC SDK.
- `pyrfc` **no basta por sí solo**: requiere instalación local del **SAP NetWeaver RFC SDK**.
- El propio repositorio público de PyRFC indica que:
  - el proyecto público ya no está mantenido
  - depende del SDK RFC de SAP
  - los binarios del SDK no deben redistribuirse embebidos libremente
- Esto hace que una implementación puramente RFC como camino principal sea mala elección para completitud local del repo.

### 2) OData/REST
- SAP S/4HANA expone múltiples APIs OData/REST, especialmente en escenarios clean-core y extensibilidad moderna.
- Esta vía:
  - evita SDK propietario local
  - usa HTTPS estándar
  - se presta a tests locales con mocks
  - encaja mejor con integraciones enterprise modernas y políticas de mínimo acoplamiento

### 3) Limitaciones reales encontradas
- sin un landscape SAP no se puede validar:
  - activación de servicios OData exactos
  - permisos de catálogo/roles
  - naming real de entity sets
  - disponibilidad real de BAPIs/RFCs en el mandante destino
  - comportamiento real de autenticación SSO/OAuth específico del cliente

## Runtime elegido y por qué

### Runtime
**Python**

### Librería principal
**requests**

### Librería opcional
**pyrfc** solo para `transport=rfc`

### Justificación
Elegí **requests + OData** como camino principal porque maximiza implementabilidad y testabilidad local, evita bloquear el conector por una dependencia propietaria y sigue una estrategia más alineada con clean-core. Mantengo **RFC** como vía secundaria para no perder compatibilidad con clientes que realmente dependan de BAPIs/RFCs.

## Autenticación soportada
Para `transport=odata`:
- `basic`
- `bearer`
- `oauth2_client_credentials`
- `custom_header`
- `none`

Para `transport=rfc`:
- credenciales RFC estándar (`ashost`, `sysnr`, `client`, `user`, `passwd`, opcional `lang` y otros parámetros RFC)

## Configuración mínima

### OData
```json
{
  "transport": "odata",
  "base_url": "https://my-s4.example.com",
  "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
  "auth_mode": "basic",
  "username": "TRIM_READER",
  "password": "env:S4_PASSWORD",
  "sap_client": "100"
}
```

### RFC
```json
{
  "transport": "rfc",
  "ashost": "sapapp.internal",
  "sysnr": "00",
  "client": "100",
  "user": "TRIM_RFC",
  "passwd": "env:SAP_PASSWD",
  "lang": "EN"
}
```

## Operaciones

### connect
- OData:
  - valida `base_url`
  - crea `requests.Session`
  - configura auth, headers, `sap-client`, TLS, retries y perfiles
- RFC:
  - valida parámetros RFC mínimos
  - intenta importar `pyrfc`
  - abre conexión usando retry policy

### test
- OData: por defecto solicita `$metadata`
- RFC: ejecuta `STFC_CONNECTION` con `REQUTEXT=trim-connectors` (salvo override)

### read
#### OData
Acepta `path`, `entity_set`, `params` y atajos como:
- `$select`
- `$filter`
- `$top`
- `$skip`
- `$orderby`
- `$expand`
- `$format`

Soporta:
- perfiles (`profile`)
- dry-run
- paginación por `@odata.nextLink` o `d.__next`
- normalización de `value` y `d.results`

#### RFC
Acepta:
- `function` o `bapi`
- `params`

Ejemplo:
```json
{
  "function": "STFC_CONNECTION",
  "params": {
    "REQUTEXT": "hello"
  }
}
```

### discover
- OData:
  - service document (`/`)
  - `$metadata`
  - resumen de perfiles configurados
- RFC:
  - lista `allowed_functions` si existen
  - devuelve limitaciones y recomendación de discovery controlado

## Ejemplos de perfiles
```json
{
  "profiles": {
    "business_partners": {
      "path": "A_BusinessPartner",
      "params": {
        "$top": 100
      }
    },
    "sales_orders": {
      "path": "A_SalesOrder",
      "params": {
        "$top": 100
      }
    }
  }
}
```

## Manejo de errores
Mapeo principal en modo OData:
- `401/403` → `auth_error`
- `404` → `read_error`
- `429` → `rate_limit`
- `5xx`, `408`, `425`, `502`, `503`, `504` → `transient_connection_error`
- otros `4xx` → `permanent_connection_error`

Además:
- logs estructurados
- secretos redactados (`password`, `Authorization`, tokens, cookies, etc.)
- retries para errores transitorios

## Dependencias y licencias

### Aprobadas localmente
- `requests`

### Con caveat fuerte
- `pyrfc`
- **SAP NetWeaver RFC SDK**

### Nota honesta de licenciamiento
La parte RFC **no puede considerarse autosuficiente** solo con este repo. Requiere componentes SAP externos y condiciones de uso/distribución ajenas al proyecto. Por eso el manifiesto queda como `approved-with-caveat`.

## Estado real de madurez
Este conector puede considerarse **implemented-v2-hardened** a nivel local por:
- connect/test/read/discover implementados
- estrategia principal sin dependencia propietaria bloqueante
- manejo de errores y retries
- documentación y manifest alineados
- tests unitarios útiles

No puede promoverse a `lab-tested` ni `field-tested` sin:
- un sistema S/4HANA real
- servicios OData activos
- o RFC real con SDK instalado y credenciales válidas

## Qué sigue fuera del repo
Solo queda pendiente lo que depende de entorno real:
- probar contra un landscape SAP real
- validar entity sets/servicios activos concretos
- validar roles/autorizaciones
- validar BAPIs o RFCs reales permitidos por el cliente
- instalar/configurar SAP NW RFC SDK si se desea usar `transport=rfc`

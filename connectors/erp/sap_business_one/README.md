# SAP Business One

## Resumen
Conector ERP para **SAP Business One** orientado principalmente a **Service Layer** por HTTPS/OData.

La decisión técnica aquí es deliberada: para dejar el conector **completo a nivel local** y coherente con la estrategia del repo, la vía principal es **Service Layer** con `requests` en Python.

## Qué se investigó

### 1) SAP Business One Service Layer
- SAP publica una **Service Layer API Reference** para SAP Business One.
- La documentación pública indica que sigue **OData** y expone entidades/acciones por HTTPS.
- La referencia pública también indica que, a partir de **SAP Business One FP 2405**, **OData v4** es la vía principal y v3 queda deprecada aunque compatible para backward compatibility.
- Esto permite implementar un conector local totalmente testeable con mocks y sin SDK propietario local.

### 2) SAP Business One DI API
- SAP también publica la **DI API Reference** para SAP Business One.
- La documentación pública de `Company` deja claro que el acceso DI API gira en torno al objeto `Company` y al ecosistema de objetos SDK del producto.
- Esa vía está mucho más ligada al stack clásico SAP B1 SDK / Windows / COM /.NET que a una estrategia Python-first portable.
- Para este repo, elegir DI API como camino principal habría sido una mala decisión: más fricción de runtime, menos testabilidad local y más dependencia de entorno específico.

### 3) Decisión final
Se elige **Service Layer** como integración principal porque:
- usa HTTPS estándar
- encaja con el core Python del repo
- permite `connect`, `test`, `read` y `discover` con mocks locales
- evita bloquear la implementación local en SDKs o despliegues Windows específicos
- es una opción moderna y razonable para SAP B1 cuando Service Layer está disponible

## Runtime elegido
- **Runtime:** Python
- **Librería principal:** `requests`

## Por qué no .NET/DI API
No porque DI API "no exista", sino porque **no es la opción más razonable para este repo**:
- este repositorio es Python-first
- la DI API se presta peor a test unitario local reproducible aquí
- Service Layer cubre mucho mejor el objetivo de dejar el conector maduro a nivel local

## Autenticación soportada

### auth_mode=service_layer_login
La opción principal. Hace login contra `POST /b1s/v2/Login` con payload:
- `CompanyDB`
- `UserName`
- `Password`
- opcionalmente `Language`

La sesión se mantiene en cookies (`B1SESSION`, y a veces `ROUTEID`).

### auth_mode=session
Permite reutilizar una sesión ya emitida por Service Layer:
- `session_id` / `B1SESSION`
- opcional `route_id` / `ROUTEID`

### auth_mode=basic
Soporte auxiliar si el despliegue real usa un proxy/gateway que lo permita.

### auth_mode=bearer
Soporte auxiliar para despliegues con gateway o capa intermedia.

### auth_mode=custom_header
Para casos especiales de reverse proxy/API gateway.

### auth_mode=none
Solo para debugging o escenarios donde la autenticación se resuelve fuera del conector.

## Configuración mínima

### Service Layer login
```json
{
  "base_url": "https://sapb1.example.internal:50000",
  "service_path": "/b1s/v2",
  "auth_mode": "service_layer_login",
  "company_db": "SBODEMOUS",
  "username": "manager",
  "password": "env:SAP_B1_PASSWORD",
  "verify_tls": true
}
```

### Reutilizando sesión existente
```json
{
  "base_url": "https://sapb1.example.internal:50000",
  "service_path": "/b1s/v2",
  "auth_mode": "session",
  "session_id": "env:SAP_B1_SESSION",
  "route_id": ".node1"
}
```

## Operaciones

### connect
- valida `base_url`
- crea `requests.Session`
- configura headers, TLS, retry policy y perfiles
- según `auth_mode`, hace login, reutiliza cookies o configura auth adicional

### test
Por defecto hace `GET $metadata` y devuelve un payload normalizado del contrato común.

### read
Acepta peticiones flexibles contra Service Layer:
- `path`
- `entity_set`
- `method`
- `params`
- `headers`
- `json` / `body`
- `data`
- `record_path`
- `response_mode`

Atajos OData soportados:
- `$select`
- `$filter`
- `$top`
- `$skip`
- `$orderby`
- `$expand`
- `$apply`
- `$format`

También soporta:
- `dry_run`
- `profiles`
- paginación por `@odata.nextLink` o `d.__next`
- GET o POST para acciones/funciones de Service Layer

### discover
- lista perfiles configurados
- inspecciona el service document (`/`)
- inspecciona `$metadata`
- resume conteos de entidades/actions cuando la respuesta lo permite

## Ejemplos de lectura

### Leer Business Partners
```json
{
  "path": "BusinessPartners",
  "$top": 10,
  "$select": "CardCode,CardName,CardType"
}
```

### Leer Items con perfil
```json
{
  "profile": "items"
}
```

### Ejecutar acción/servicio por POST
```json
{
  "method": "POST",
  "path": "SQLQueries('MyQuery')/List",
  "json": {
    "ParamList": "DocEntry=1"
  }
}
```

## Perfiles de ejemplo
```json
{
  "profiles": {
    "business_partners": {
      "path": "BusinessPartners",
      "params": {
        "$top": 100
      }
    },
    "items": {
      "path": "Items",
      "params": {
        "$top": 100
      }
    },
    "orders": {
      "path": "Orders",
      "params": {
        "$top": 100
      }
    }
  }
}
```

## Manejo de errores
Mapeo principal:
- `401/403` → `auth_error`
- `404` → `read_error`
- `429` → `rate_limit`
- `408`, `409`, `425`, `5xx` → `transient_connection_error`
- otros `4xx` → `permanent_connection_error`

Además:
- logs estructurados
- redacción de secretos, tokens, cookies y sesiones
- retries para errores transitorios
- respuesta uniforme del contrato común

## Descubrimiento y metadatos
Este conector no finge discovery mágico profundo del modelo de negocio. Lo que sí hace localmente es:
- descubrir el documento de servicio
- leer `$metadata`
- exponer previews y conteos útiles
- dejar perfiles reutilizables para dominios típicos

## Qué queda pendiente solo por entorno real
A partir de aquí, lo único que no se puede cerrar desde local es:
- disponibilidad real del servidor SAP Business One Service Layer
- credenciales reales
- `CompanyDB` real
- permisos/autorizaciones reales
- comportamiento exacto de entities/actions habilitadas en ese tenant/sistema
- peculiaridades reales de reverse proxy/certificados/puertos del cliente

## Estado real de madurez
**implemented-v2-hardened** a nivel local.

Eso significa:
- implementación funcional y endurecida en repo
- docs, manifest y tests coherentes
- listo para validación con sistema real

Todavía **no** significa:
- `lab-tested`
- `field-tested`
- `production-ready`

Eso solo puede afirmarse tras probar contra un SAP B1 real.

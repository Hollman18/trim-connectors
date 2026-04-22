# acumatica

- Category: erp
- Runtime: python
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: requests
- Covered transports: Contract-based REST API and OData

## Resumen ejecutivo
El conector `acumatica` quedó implementado de forma **seria y usable** para **Acumatica vía login de sesión (`/entity/auth/login`) + lecturas REST contract-based + OData**. Se añadieron `profiles`, `dry_run`, `discover`, metadata de traza, y guardrails para bloquear mutaciones accidentales en `read()`.

## Decisión técnica
Se eligió la vía **REST contract-based + OData** porque es la más razonable, portable y verificable localmente para una integración runtime-facing de Acumatica en este repo. No se finge cobertura universal de entidades/campos: eso depende del tenant real, endpoints publicados, versiones y customizaciones.

## Cobertura actual
- login por sesión/cookie
- `test`, `read`, `discover`
- lectura REST contract-based
- lectura OData
- descubrimiento de `/entity` y `/odata` cuando el tenant los expone
- `profiles`
- `dry_run`
- metadata runtime-facing: `query_trace`, `record_count`, `status_code`, `request`
- guardrails: `read()` bloquea métodos mutantes por defecto
- errores estructurados con mapeo HTTP honesto

## Lo que NO cubre
- escritura/mutación por defecto
- validación universal de schemas/fields custom
- SOAP/import scenarios ni todos los patrones de customization de Acumatica
- promesas falsas sobre entidades publicadas si el tenant no las expone

## Configuración mínima
```json
{
  "base_url": "https://erp.example.com",
  "username": "api-user",
  "password": "env:ACUMATICA_PASSWORD"
}
```

## Configuración típica
```json
{
  "base_url": "https://erp.example.com",
  "username": "api-user",
  "password": "env:ACUMATICA_PASSWORD",
  "company": "TenantA",
  "branch": "HQ",
  "profiles": {
    "customers": {
      "mode": "entity",
      "endpoint": "Default",
      "version": "22.200.001",
      "record": "Customer",
      "params": {"$top": 10}
    }
  }
}
```

## Ejemplo de read REST contract-based
```json
{
  "mode": "entity",
  "endpoint": "Default",
  "version": "22.200.001",
  "record": "Customer"
}
```

## Ejemplo de read OData
```json
{
  "mode": "odata",
  "entity_set": "SalesOrder"
}
```

## Ejemplo de profile
```json
{
  "profile": "customers"
}
```

## Pendientes reales
- tenant Acumatica real
- credenciales, company/branch y permisos reales
- endpoints/versions reales publicados en `/entity`
- entity sets OData reales y customizaciones del tenant
- validación de campos/contratos específicos de negocio

## Estado final de madurez
**implemented-locally-hardened**

Honestamente: la capa runtime-facing quedó fuerte; lo pendiente real es validación contra un tenant vivo y sus contratos reales.
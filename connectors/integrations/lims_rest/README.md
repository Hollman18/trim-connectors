# lims_rest

- Category: integrations
- Status: implemented-v2-hardened
- Auth: apikey base manifest, but runtime supports none/apikey/bearer/basic/oauth2_client_credentials/custom_header
- Recommended library: requests

## Purpose
Connector especializado para integrar LIMS modernos expuestos por HTTP northbound, especialmente cuando la superficie real es REST/JSON u OData.

## Vía de integración elegida
Para este repo la vía más realista y reusable no es un SDK específico de vendor, sino **Python + requests** sobre HTTP/REST con soporte explícito para convenciones **OData**. Motivo:
- muchos LIMS empresariales modernos publican superficies HTTP/JSON directa o indirectamente
- varios vendors usan semántica OData o formas compatibles (`value`, `@odata.nextLink`, `$select`, `$filter`, `$expand`)
- incluso cuando hay middleware delante (API gateway, iPaaS, reverse proxy, ESB), la integración northbound acaba siendo HTTP autenticado
- esta vía encaja mejor con la arquitectura Python-first del repo y evita claims falsos sobre SDKs propietarios o stacks cerrados

## Qué soporta
- `connect()` con validación de `base_url`, `service_root`, `api_style`, retries y TLS
- auth heredada del conector `rest_api`: none, apikey, bearer/token, basic, oauth2 client credentials, custom header
- `test()` sobre service document o healthcheck configurado
- `read()` genérico por `path` o especializado por `entity_set`
- shortcuts OData: `select`, `filter`, `expand`, `orderby`, `search`, `top`, `skip`, `count`
- generación de path por entidad y clave (`entity_set + item_id/key`)
- paginación por `@odata.nextLink`
- profiles automáticos para entity sets conocidos/configurados
- `discover()` con:
  - capacidades soportadas
  - profiles configurados
  - entity sets configurados
  - resumen de service document OData
  - resumen de `$metadata` XML
  - resumen OpenAPI si el endpoint existe y se configura
- logging y redacción de secretos heredados del runtime HTTP base

## Configuración mínima
```json
{
  "base_url": "https://lims.example.com",
  "service_root": "/odata/v4/LIMS",
  "auth_mode": "bearer",
  "access_token": "env:LIMS_TOKEN"
}
```

## Configuración recomendada para OData
```json
{
  "base_url": "https://lims.example.com",
  "service_root": "/odata/v4/LIMS",
  "api_style": "odata",
  "auth_mode": "bearer",
  "access_token": "env:LIMS_TOKEN",
  "entity_sets": ["Samples", "Results", "Tests", "Orders", "Instruments"],
  "sample_entity_set": "Samples",
  "result_entity_set": "Results",
  "test_entity_set": "Tests",
  "service_document_path": "/",
  "metadata_document_path": "/$metadata",
  "verify_tls": true,
  "max_retries": 3
}
```

## Ejemplos de lectura

### Leer samples
```python
connector.read({
  "entity_set": "Samples",
  "select": "SampleId,Status,ReceivedAt",
  "filter": "Status eq 'Released'",
  "top": 50,
  "count": True
})
```

### Leer un sample concreto
```python
connector.read({
  "entity_set": "Samples",
  "item_id": "SAMPLE-1001"
})
```

### Leer por profile
```python
connector.read({
  "profile": "results",
  "filter": "ResultStatus eq 'Approved'",
  "top": 100
})
```

### Leer un path exacto del tenant
```python
connector.read({
  "path": "/CustomApi/v1/coa/12345",
  "method": "GET"
})
```

## Discover
`discover()` no promete inventariar automáticamente un LIMS entero. Hace lo máximo razonable a nivel local:
- informa capacidades y profiles
- lista entity sets configurados localmente
- intenta leer el service document si existe
- intenta leer `$metadata` si existe
- si además se define `openapi_path`, resume OpenAPI igual que el conector HTTP base

## Notas honestas
- LIMS real, auth real, datasets reales, permisos y shape exacto de entidades siguen dependiendo del entorno destino.
- No se implementa escritura/mutación: el alcance aquí es connect/test/read/discover.
- No todos los LIMS usan OData puro; por eso el conector conserva lectura genérica por `path` además de shortcuts OData.
- La madurez local es alta para un conector northbound HTTP genérico de LIMS, pero no debe marcarse como `lab-tested` ni `production-ready` sin validación contra una instancia real.

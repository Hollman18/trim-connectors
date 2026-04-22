# LIMS REST / OData genérico

## Qué es
Conector Trim para LIMS modernos expuestos por HTTP northbound. Está pensado para cubrir la ruta más realista y transversal del mercado: APIs REST/JSON y variantes con semántica OData.

## Qué investigué y conclusión técnica
La investigación práctica disponible desde este entorno confirma el patrón de mercado más útil para este repo:
- vendors LIMS grandes siguen posicionando sus plataformas como suites conectables e integrables por web
- para un catálogo como `trim-connectors`, la forma reusable y honesta de capturar esa integración no es atarse a un SDK propietario concreto, sino endurecer un cliente HTTP con soporte OData
- OData es especialmente razonable porque muchos northbound enterprise APIs exponen colecciones con formas tipo `value`, `@odata.nextLink`, `@odata.count`, `$select`, `$filter`, etc.

Por eso la decisión de implementación es:
**Python + requests + especialización sobre el runtime HTTP compartido (`rest_api`)**.

## Por qué este runtime
- encaja con la estrategia Python-first del repo
- `requests` ya está alineado con el catálogo y evita introducir deuda innecesaria
- OData no requiere un SDK pesado para lectura segura; es HTTP con convenciones conocidas
- permite dejar la única deuda donde debe estar: LIMS real / tenant real / auth real / datasets reales

## Alcance implementado
### Connect
- valida `base_url`
- soporta `service_root` para construir la raíz real del servicio
- acepta `api_style` (`auto`, `odata`, `rest`, `openapi`)
- hereda auth modes y guardrails del conector REST base
- configura defaults OData razonables (`record_path=value`, `@odata.nextLink`)

### Test
- dry-run útil con metadata de configuración
- test real contra `healthcheck_path` / service document

### Read
- lectura genérica por `path`
- lectura especializada por `entity_set`
- metadata de trazabilidad runtime-facing (`query_trace`, `entity_set`, `logical_entity`, `api_style`)
- atajos OData:
  - `select`
  - `filter`
  - `expand`
  - `orderby`
  - `search`
  - `top`
  - `skip`
  - `count`
- construcción automática de URLs de entidad por clave (`item_id`, `entity_id`, `key`)
- soporte de `entity_key_format`: `auto`, `string`, `numeric`, `guid`, `raw`
- paginación con `@odata.nextLink`

### Discover
- capacidades soportadas
- profiles configurados
- entity sets configurados
- service document OData resumido
- `$metadata` XML resumido
- OpenAPI resumido cuando existe endpoint configurado
- estrategia best-effort: errores por documento (`service_document_error`, `metadata_document_error`, `openapi_error`) sin ocultar los demás hallazgos

## Ejemplos de configuración
### OData típico con bearer
```json
{
  "base_url": "https://lims.example.com",
  "service_root": "/odata/v4/LIMS",
  "api_style": "odata",
  "auth_mode": "bearer",
  "access_token": "env:LIMS_TOKEN",
  "entity_sets": ["Samples", "Results", "Tests"],
  "sample_entity_set": "Samples",
  "result_entity_set": "Results",
  "test_entity_set": "Tests"
}
```

### REST puro con API key
```json
{
  "base_url": "https://lims.example.com/api",
  "api_style": "rest",
  "auth_mode": "apikey",
  "api_key": "env:LIMS_API_KEY",
  "api_key_name": "X-API-Key"
}
```

## Ejemplos de read
### Colección de samples
```json
{
  "entity_set": "Samples",
  "select": "SampleId,Status,ReceivedAt",
  "filter": "Status eq 'Released'",
  "top": 50,
  "count": true
}
```

### Resultado puntual
```json
{
  "entity_set": "Results",
  "item_id": "RES-1001"
}
```

### Endpoint exacto publicado por el tenant
```json
{
  "path": "/api/v1/certificates/coa/COA-7788",
  "method": "GET"
}
```

## Errores y resiliencia
- retries sobre fallos transitorios HTTP heredados del runtime base
- mapping estructurado de 401/403/404/409/422/429/5xx
- redacción de secretos en logs y dry-run previews
- envelope JSON común de Trim

## Qué queda pendiente solo por entorno real
- existencia real de endpoints y service root
- credenciales reales
- permisos reales
- nombres reales de entity sets / rutas / filtros
- shape real de payloads del LIMS
- límites reales de rate limiting y paginación del vendor

## Estado honesto de madurez
**implemented-v2-hardened** a nivel local.

No está en skeleton: ya tiene implementación útil, tests locales, docs, manifest y discovery realista para northbound HTTP/OData. Pero no puede declararse `lab-tested`, `field-tested` ni `production-ready` sin una instancia LIMS real publicada y validada extremo a extremo.

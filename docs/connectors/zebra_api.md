# zebra_api

- Category: iot
- Runtime: python
- Transport: SGD over raw TCP
- Status: implemented-locally-hardened

## Executive summary
`zebra_api` quedó modelado sobre **Zebra Link-OS SGD** en lugar de sobre un supuesto REST universal. Es la decisión más defendible para este repo porque permite cubrir operaciones útiles de inventario/diagnóstico con una superficie local realista y relativamente estable: `getvar`, lotes de `getvar`, `file.dir` y discover configurable.

## Why this surface
Zebra tiene múltiples líneas de producto y varias superficies posibles, pero no una sola API local HTTP/REST homogénea que pueda venderse honestamente como `zebra_api` genérica para el repo. SGD sobre TCP sí es una base pragmática para gran parte del parque de impresoras Zebra Link-OS.

## Supported operations
- `connect`
- `test`
- `read`
  - `getvar`
  - `getvars`
  - `do` (safe subset)
  - `raw_command`
- `discover`
- `profiles` para consultas SGD repetibles
- metadata de trazabilidad (`query_trace`, `preflight_summary`)
- guardrail de `raw_command` contra multilinea por defecto y contenido de escritura/reset obvio

## Typical config
```json
{
  "connector_id": "zebra_api",
  "host": "192.168.1.50",
  "port": 9100,
  "preflight_vars": ["device.unique_id", "apl.name", "ip.addr"]
}
```

## Honest limitations
Environment validation is still required for:
- exact supported SGD variables per model/firmware
- file directory devices/volumes
- real printer response quirks
- any cloud or non-printer Zebra product families

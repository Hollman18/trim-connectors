# Action Plan — Priority 1 Hardening

> Historical hardening plan from an earlier repo stage. Still useful for background, but no longer the authoritative representation of current catalog maturity.

Plan de endurecimiento inmediato para los 10 conectores prioritarios.

## Objetivo
Pasar de `implemented-v1 / dry-run` a un estado mucho más confiable y gobernado.

## Línea 1 — Licencias
- verificar repo oficial y LICENSE real de cada paquete
- revisar dependencias transitivas críticas
- marcar conector como `approved`, `review`, `blocked`

## Línea 2 — Compatibilidad
- fijar versiones mínimas y recomendadas
- registrar Python soportado
- registrar SO soportado
- registrar dependencias nativas/SDKs externos

## Línea 3 — Conectividad real
- levantar laboratorio mínimo por familia
- probar connect/test/read/discover
- capturar errores comunes y timeouts reales

## Línea 4 — Resiliencia
- agregar retry/backoff común en `core`
- clasificar errores transitorios vs permanentes
- respetar máximo 3 reintentos

## Línea 5 — Profundidad de lectura
- OT: tags, browse, estados, registros, calidad, alarmas
- ERP/CRM: entidades, filtros, incremental, paginación, metadata
- DB: tablas, schemas, safe-query helpers

## Línea 6 — Documentación final
- docs exhaustiva por conector
- configuración mínima y avanzada
- límites, troubleshooting y ejemplos reales

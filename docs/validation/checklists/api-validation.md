# API Validation Checklist

Checklist para validación real de conectores HTTP/REST/OData/SaaS.

## Preflight
- base URL confirmada
- tenant/service root confirmado
- auth mode confirmado
- scopes/permisos confirmados
- throttling/rate limit conocido
- entidad/recurso objetivo conocido

## Smoke test mínimo
- `connect`
- `test`
- una `read` simple
- una paginación simple si aplica
- `discover` si aplica

## Verificar
- 401/403 correctamente mapeados
- 429 correctamente mapeado
- paginación real
- shape real del payload
- filtros básicos funcionales

## Evidencia a guardar
- producto/tenant/version
- auth real usada
- endpoints probados
- entidad/recurso probado
- observaciones

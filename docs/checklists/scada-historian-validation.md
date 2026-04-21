# SCADA / Historian Validation Checklist

Checklist para validación real de SCADA, historian y capas OT northbound.

## Preflight
- gateway/server/historian confirmado
- endpoint/surface confirmado
- auth/permisos confirmados
- tags/points/attributes conocidos
- ventana histórica o actual definida

## Smoke test mínimo
- `connect`
- `test`
- lectura current
- lectura history si aplica
- `discover` mínimo

## Verificar
- shape real del payload
- timestamps razonables
- calidad/status si aplica
- paginación/continuation si aplica
- diferencias entre entornos/site-specific

## Evidencia a guardar
- plataforma/version
- provider/historian
- tags/paths/attributes probados
- rango temporal probado
- observaciones

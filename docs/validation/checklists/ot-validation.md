# OT Validation Checklist

Checklist para validación real de conectores OT/PLC/protocolo/gateway.

## Preflight
- reachability de red confirmada
- puertos confirmados
- certificados/trust si aplica
- rutas/gateways/serial params confirmados
- mapa de tags/registers/objects confirmado
- ventana de prueba aprobada

## Smoke test mínimo
- `connect`
- `test`
- una `read` real conocida
- `discover` mínimo si aplica
- error controlado por tag/objeto inválido si es seguro hacerlo

## Verificar
- reconnect
- timeouts razonables
- resultados parciales correctos
- valores plausibles
- estabilidad bajo 2-3 lecturas seguidas

## Evidencia a guardar
- equipo/vendor/modelo
- firmware/software/runtime
- red/puerto/protocolo
- variables/nodos/objetos probados
- observaciones

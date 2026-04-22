# Database Validation Checklist

Checklist para validación real de conectores de base de datos.

## Preflight
- host/endpoint confirmado
- puerto confirmado
- usuario confirmado
- permisos read-only confirmados
- TLS requerido o no requerido confirmado
- esquema/base objetivo confirmado

## Smoke test mínimo
- `connect`
- `test`
- `read` simple
- `discover` simple
- query con parámetros si aplica

## Verificar
- latencia razonable
- errores de auth razonables
- errores de permisos razonables
- resultados parciales/limitados correctos
- catálogos grandes sin colapso

## Evidencia a guardar
- versión de motor
- versión de driver
- TLS sí/no
- usuario/rol probado
- esquemas/tablas probadas
- observaciones

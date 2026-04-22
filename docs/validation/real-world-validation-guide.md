# Real-World Validation Guide

Guía para la siguiente fase del repo: dejar como única deuda la conexión y validación real.

## Qué significa que un conector esté “cerrado localmente”
- implementación completa a nivel de código
- manifest coherente
- docs exhaustiva
- tests unitarios/contract/smoke locales
- errores/retries/logging alineados con el core
- sin placeholders evitables

## Qué sigue pendiente por entorno real
Solo debe quedar pendiente lo que requiere:
- endpoint/gateway real
- tenant real
- credenciales reales
- permisos reales
- certificados reales
- PLC/broker/DB/API real
- validación de firmware/versión/edición/licencia

## Checklist de validación real
### OT / OPC / PLC
- reachability de red
- certificados y trust
- browse namespace/tags real
- lectura de nodos reales
- latencia/timeout/reconnect real

### MQTT
- broker real
- ACLs por topic
- TLS/WSS real
- retained/QoS/reason codes reales

### Databases
- credenciales reales
- TLS real
- permisos read-only reales
- catálogos grandes
- pooling/PgBouncer si aplica

### ERP / SaaS / APIs
- tenant real
- app registration real
- scopes/permisos reales
- entidades/servicios reales
- paginación y throttling reales

## Regla de honestidad
No promover a `lab-tested`, `field-tested` o `production-ready` sin evidencia de esta fase.

# Maturity Levels

Estado formal de madurez de un conector dentro de `trim-connectors`.

## research
Solo investigación, documentación inicial o decisión de runtime. No implica código útil.

## skeleton
Estructura del conector creada con manifest/docs/base code, pero sin implementación suficientemente útil.

## implemented-v1
Implementación inicial funcional. Puede soportar dry-run, connect/test/read básico y validación de schema, pero aún no implica validación fuerte en laboratorio o campo.

## implemented-v2
Implementación ya endurecida respecto a v1. Debe aportar mejores guardrails, cobertura de tests local más fuerte y mejor manejo de errores/configuración, pero todavía sin reclamar evidencia suficiente de laboratorio o campo.

## implemented-v2-hardened
Variante más madura dentro de la familia implemented. Debe incluir endurecimiento explícito de seguridad/operación y tests locales serios, pero sigue por debajo de `lab-tested` mientras no exista validación controlada con evidencia.

## implemented-locally
Conector implementado de forma completa a nivel local, con deuda restante concentrada en conexión/credenciales/permisos/entorno real.

## implemented-locally-hardened
Conector muy fuerte a nivel local, con hardening claro, buena cobertura de tests y sin deuda local evitable obvia. La deuda restante debe ser casi exclusivamente la validación real.

## lab-tested
Validado en laboratorio, simulador o entorno controlado con evidencia de conectividad y lectura útil.

## field-tested
Validado contra un sistema real en cliente, planta o entorno real equivalente.

## production-ready
Conector estabilizado, con dependencias/licencias revisadas, documentación fuerte, tests mínimos serios y validación real suficiente para uso sostenido.

## Regla importante
No promover un conector de estado por intuición. Debe existir evidencia documentada de por qué cambió de nivel.

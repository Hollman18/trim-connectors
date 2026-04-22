# Native Connectors

Guía base para futuros conectores no implementados en Python.

## Cuándo usar runtime nativo
- SDK oficial materialmente mejor en .NET / Java / Go / C++
- mejor estabilidad del protocolo fuera de Python
- restricciones de packaging/latencia/concurrencia
- conectores Windows/COM/SDK propietario difíciles en Python

## Contrato mínimo
Todo conector nativo debe:
- aceptar input estructurado
- devolver el schema JSON común
- no emitir secretos en logs
- devolver errores estructurados
- documentar build/runtime requirements

## Ejecución
El runner base para esto vive en `core/native_runner.py`.

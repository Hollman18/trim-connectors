# modbus_tcp Hardening Notes

Este documento registra el endurecimiento aplicado al conector `modbus_tcp` como primer conector del Top 50.

## Mejoras aplicadas
- validación más estricta de parámetros
- soporte explícito de funciones Modbus comunes
- metadata de lectura más clara
- discover más útil
- documentación exhaustiva mejorada
- config más completa
- tests unitarios específicos
- decoding adicional de `uint64`, `int64` y `float64`
- decoding de `string` fija por cantidad explícita de registros
- soporte de `bitmask` y `flags` para status words numéricos
- ajuste de madurez local a `implemented-v2-hardened`

## Pendiente futuro
- writes controlados
- decode de BCD o codificaciones propietarias por vendor
- catálogo de profiles por vendor/modelo
- pruebas contra simulador Modbus o dispositivo real
- lab-tested con evidencia

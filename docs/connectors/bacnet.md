# bacnet

- Category: ot
- Runtime: python
- Status: implemented-locally
- Auth: ip_port
- Recommended library/SDK: bacpypes3
- Compatibility status: locally validated, real BACnet/IP validation pending

## Resumen ejecutivo
`bacnet` quedó implementado como un conector **BACnet/IP** honesto y utilizable localmente para este repo: cubre descubrimiento de dispositivos y lecturas genéricas de propiedades BACnet por `ReadProperty`, con config robusta, perfiles, dry-run, manejo de errores y tests unitarios.

No intenta fingir cobertura del universo BACnet completo. Delimita explícitamente lo que sí cubre y lo que no:
- sí: **BACnet/IP**, discovery tipo `Who-Is/I-Am`, lecturas de propiedades, enriquecimiento básico de dispositivos
- no: **MS/TP**, writes, COV, routing/BBMD avanzado, file services, trend log services, modelado vendor-specific profundo

## Qué investigué y decisión técnica
La vía realista para este repo era usar un stack Python orientado a **BACnet/IP** y centrarse en las operaciones northbound más razonables para un catálogo genérico:
- discovery de dispositivos
- identificación de `device_id` y `address`
- lectura de propiedades estándar (`object-name`, `present-value`, etc.)
- alcance explícito y mantenible

### Alternativas consideradas
1. **Python + bacpypes3**
   - mejor alineación con el runtime del repo
   - biblioteca BACnet reconocible para BACnet/IP en Python
   - suficiente para discovery y property reads
   - permite aislar la deuda real al entorno/dispositivos

2. **Rehacerlo en otro runtime**
   - aumentaba complejidad operativa
   - rompía consistencia con el catálogo existente
   - no aportaba valor proporcional para cerrar deuda local

3. **Prometer cobertura completa de BACnet**
   - sería deshonesto
   - BACnet real depende mucho de red, routers, BBMD, segmentación y particularidades por dispositivo/vendor
   - mejor dejar el conector fuerte en BACnet/IP + property reads genéricos

### Decisión final
**Python + bacpypes3**

Porque es la elección más razonable para este repo hoy: mantiene coherencia, permite un conector útil y deja la deuda restante únicamente en red/dispositivos reales.

## Implementación realizada
### `connect`
- valida config BACnet/IP
- construye `address` remoto desde `host:port`
- normaliza `local_address` para el stack BACnet/IP local
- soporta `device_id` por defecto
- soporta tuning de retry/backoff/timeouts
- soporta `dry_run`
- usa un adaptador live dependency-gated para `bacpypes3`

### `test`
- en `dry_run` devuelve estado configurado
- en live intenta discovery acotado y devuelve conteo de dispositivos descubiertos
- deja visible `address`, `local_address` y `device_id`

### `read`
- soporta lectura simple o múltiple por `requests`
- acepta:
  - `object_identifier: "analog-input,1"`
  - o `object_type` + `object_instance`
  - `property_identifier`
  - `array_index`
  - `address`
  - `device_id`
- si hay `device_id` y no se pasa objeto, resuelve por defecto el objeto `device,<device_id>` para propiedades de dispositivo
- soporta `profile`
- soporta `partial` cuando unas lecturas fallan y otras no
- normaliza valores y expone intentos/retries

### `discover`
- expone notas claras de alcance
- devuelve configuración efectiva relevante
- en `dry_run` devuelve preview razonable
- en live ejecuta discovery acotado y puede enriquecer cada dispositivo con:
  - `object-name`
  - `vendor-name`
  - `model-name`
  - `description`
- captura warnings de enriquecimiento sin romper todo el discover

## Configuración relevante
Campos principales:
- `host`, `port`, `address`
- `device_id`
- `local_bind_host`, `local_bind_port`, `local_network_prefix`
- `timeout_seconds`, `read_timeout_seconds`, `discover_timeout_seconds`
- `max_retries`, `retry_total_time_budget_seconds`, `retry_base_delay_seconds`, `retry_backoff_multiplier`, `retry_max_delay_seconds`
- `discover_address`, `discover_low_limit`, `discover_high_limit`, `discover_max_devices`
- `discover_enrich_properties`
- `read_max_requests`
- `use_target_for_discovery`
- `profiles`
- `dry_run`

## Ejemplos
### Config mínima
```json
{
  "host": "192.168.1.40"
}
```

### Leer `present-value`
```json
{
  "device_id": 1001,
  "object_identifier": "analog-input,1",
  "property_identifier": "present-value"
}
```

### Leer propiedad del objeto device
```json
{
  "device_id": 1001,
  "property_identifier": "object-name"
}
```

### Lectura múltiple
```json
{
  "requests": [
    {
      "device_id": 1001,
      "object_identifier": "analog-input,1",
      "property_identifier": "present-value"
    },
    {
      "device_id": 1001,
      "object_identifier": "analog-input,1",
      "property_identifier": "status-flags"
    }
  ]
}
```

## Qué NO cubre deliberadamente
- BACnet MS/TP
- writes / commands
- COV subscriptions
- router/BBMD orchestration avanzada
- confirmación de todos los object types y propiedades vendor-specific
- claims de interoperabilidad universal BACnet

Eso no es una carencia accidental: es una delimitación intencional para no fingir cobertura que depende del entorno real.

## Pruebas locales añadidas
Se añadieron tests unitarios que cubren:
- normalización de config y connect en dry-run
- connect live con cliente fake
- lectura simple de propiedad
- fallback al objeto `device,<device_id>`
- `partial` cuando falla una de varias lecturas
- profiles
- test live con discovery fake
- discover live con enriquecimiento de propiedades
- validación de límites y config inválida

## Dependencias
Se declaró `bacpypes3` en `requirements/ot.txt` para el runtime OT. El entorno actual del agente no trae `pip`, así que la validación aquí fue por tests unitarios con cliente fake y no por instalación efectiva del paquete en esta sesión.

## Qué queda pendiente SOLO por entorno real
Solo estas piezas:
- red BACnet/IP real alcanzable
- dispositivos reales que respondan a discovery y property reads
- `device_id`, objetos y propiedades reales del deployment
- routers/BBMD/segmentación/firewalls reales

## Estado final de madurez real
**implemented-locally**

Interpretación honesta:
- sí: el scaffold quedó reemplazado por una implementación local seria
- sí: connect/test/read/discover, config, errores, docs y tests quedaron resueltos localmente
- sí: la deuda restante está concentrada en entorno BACnet real
- no: todavía no se reclama `field-tested` ni `production-ready` porque no hubo red/dispositivo BACnet real en esta sesión

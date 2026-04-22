# modbus_tcp

## Qué es
Conector robusto de Modbus TCP para integrar PLCs, medidores, gateways y equipos industriales que exponen registros o bits por TCP.

## Por qué es prioritario
- altísima adopción en industria y utilities
- muy frecuente en Colombia y LatAm
- patrón base reusable para muchos equipos OT
- útil para producción, energía, estados de máquina y señales discretas

## Runtime decidido
- **Python**

## Librería principal
- `pymodbus`

## Tipo de autenticación
- `ip_port`

## Qué puede leer
- holding registers
- input registers
- coils
- discrete inputs
- point lists por consulta
- profiles definidos en config

## Decoding soportado en esta pasada
- `uint16`
- `int16`
- `uint32`
- `int32`
- `float32`
- `uint64`
- `int64`
- `float64`
- `string` de longitud fija por registros
- `bool`
- control explícito de `byte_order`
- control explícito de `word_order`
- transformación con `scale` y `offset`
- unidad de ingeniería con `engineering_unit`
- `bitmask` y `flags` para interpretar status words numéricos

## Datos industriales típicos
- contadores de producción
- estados de marcha/paro
- alarmas discretas
- consumo energético
- variables de proceso
- totalizadores
- presiones/temperaturas como `float32`
- contadores grandes o energía acumulada como `uint64`
- nombres de receta/lote/modelo en ventanas fijas de registros
- palabras de estado con bits documentados por el vendor

## Requisitos de red
- TCP/502 o puerto configurado por el equipo
- reachability desde el host donde corre el conector
- firewall OT/IT correctamente abierto
- identificación del `unit/slave id` si aplica

## Configuración mínima
```json
{
  "host": "192.168.1.100",
  "port": 502,
  "unit": 1
}
```

## Configuración ampliada
```json
{
  "host": "192.168.1.100",
  "port": 502,
  "unit": 1,
  "vendor": "schneider",
  "source_type": "plc",
  "timeout_seconds": 5,
  "max_retries": 2,
  "address_base": "zero",
  "byte_order": "big",
  "word_order": "big",
  "dry_run": false,
  "profiles": {
    "line_1": {
      "domain": "production",
      "points": [
        {"name": "parts_ok", "function": "holding", "address": 100, "datatype": "uint16"},
        {"name": "pressure", "function": "holding", "address": 110, "datatype": "float32", "engineering_unit": "bar"},
        {
          "name": "status_word",
          "function": "holding",
          "address": 120,
          "datatype": "uint16",
          "bitmask": 2,
          "flags": [
            {"name": "run", "bit": 0},
            {"name": "fault", "bit": 1},
            {"name": "ready", "bit": 3}
          ]
        }
      ]
    }
  }
}
```

## Consulta mínima de lectura
```json
{
  "function": "holding",
  "address": 0,
  "count": 10,
  "unit": 1
}
```

## Consulta tipada de un punto
```json
{
  "function": "holding",
  "address": 200,
  "datatype": "float32",
  "byte_order": "little",
  "word_order": "little",
  "scale": 0.1,
  "offset": 0,
  "engineering_unit": "bar",
  "unit": 1,
  "domain": "quality"
}
```

## Ejemplo de 64-bit
```json
{
  "function": "input",
  "address": 300,
  "datatype": "uint64",
  "unit": 1,
  "domain": "energy"
}
```

## Ejemplo de string fijo
```json
{
  "function": "holding",
  "address": 500,
  "datatype": "string",
  "count": 8,
  "string_encoding": "ascii",
  "string_strip": true,
  "unit": 1
}
```

## Consulta por points
```json
{
  "points": [
    {"name": "speed", "function": "holding", "address": 10, "datatype": "uint16", "engineering_unit": "rpm", "domain": "production"},
    {"name": "temperature", "function": "holding", "address": 12, "datatype": "float32", "engineering_unit": "°C", "domain": "quality"},
    {"name": "run_fb", "function": "coil", "address": 0, "datatype": "bool"},
    {"name": "recipe_name", "function": "holding", "address": 40, "datatype": "string", "count": 6},
    {"name": "status_word", "function": "holding", "address": 50, "datatype": "uint16", "flags": {"run": 1, "fault": 2, "ready": 8}}
  ]
}
```

## Consulta por profile
```json
{
  "profile": "line_1"
}
```

## Funciones soportadas
- `holding`
- `input`
- `coil`
- `discrete`

## Notas de direccionamiento
- por defecto `address` se interpreta en base cero (`address_base = "zero"`)
- si el mapa del vendor viene en base uno, usar `address_base = "one"`
- el conector conserva la dirección pedida en los records y envía la dirección Modbus normalizada (`wire_address`) en metadata

## Notas de ejecución real
- el conector agrupa puntos contiguos por función/unidad/base para bajar la cantidad de requests
- el acceso al cliente está serializado porque el cliente síncrono de `pymodbus` no es thread-safe
- si la lectura falla por socket roto, hace un reconnect path una vez antes de devolver error
- la salida enriquecida expone `raw`, `decoded` y `quality` sin romper el schema común
- los `flags` y `bitmask` solo aplican sobre registros numéricos ya decodificados
- `string` requiere `count` explícito para evitar ambigüedad local sobre longitud

## Ejemplo desde OpenClaw
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector modbus_tcp --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector modbus_tcp --dry-run --read --query-json '{"function":"holding","address":0,"datatype":"string","count":4}'
PYTHONPATH=/root/trim-connectors python3 scripts/validate_schema.py --connector modbus_tcp
```

## Estructura del JSON que retorna
Retorna el schema común con:
- `connector`
- `status`
- `source`
- `timestamp`
- `data.domain`
- `data.records`
- `data.metadata`
- `elapsed_seconds`
- `error`

Cada record de Modbus TCP ahora puede retornar:
- `name`
- `address`
- `wire_address`
- `value`
- `raw`
- `decoded`
- `quality`
- `unit`
- `function`
- `datatype`
- `scale`
- `offset`
- `engineering_unit`
- `byte_order`
- `word_order`
- `string_encoding`
- `bitmask`
- `masked_value`
- `mask_match`
- `flags`
- `active_flags`
- `data.metadata.preflight_summary`
- `data.metadata.query_trace`
- `data.metadata.record_count`

## Limitaciones conocidas
- no hace browse real del mapa de registros porque Modbus no lo ofrece nativamente
- requiere conocimiento previo del mapa de registros del equipo
- no implementa writes todavía
- no cubre BCD ni codificaciones propietarias del vendor
- strings solo cubren longitud fija por registros; no hay convención universal garantizada entre vendors
- los profiles son configurables, pero no existe aún un catálogo vendor/modelo en el repo
- no hay evidencia de integración contra un equipo de planta real dentro de este repo

## Errores comunes
- host/puerto incorrecto
- `unit` incorrecto
- confundir base cero con base uno en el mapa de registros
- confundir `byte_order` o `word_order` del vendor
- dirección fuera de rango
- firewall bloqueando TCP/502
- equipo que responde lento o intermitente
- mapa de registros mal documentado
- asumir que un string o status word usa la misma convención en todos los vendors

## Recomendación operativa
Usarlo como conector base para integrar:
- contadores de producción
- estados máquina
- medidores de energía
- señales de PLCs y gateways
- variables analógicas tipadas con ingeniería
- totalizadores 64-bit
- status words interpretados por máscara

Después, extenderlo con:
- writes controlados
- catálogo de perfiles vendor/modelo
- pruebas con simulador Modbus o equipo real validado
- lab-tested con evidencia

## Madurez real
Queda mejor clasificado como **implemented-v2-hardened**: localmente fuerte y bien cubierto en tests, pero todavía no hay evidencia de simulador/lab/equipo real en este repo para venderlo como más que eso.

## Metadata runtime-facing
- La metadata runtime ahora también incluye `preflight_summary` con defaults efectivos y límites honestos del conector.
- Las lecturas single/points incluyen `query_trace` para mostrar cómo quedaron dirección wire, agrupación de requests y puntos resueltos.
- Esto mejora trazabilidad local; no reemplaza validación real del mapa de registros ni del equipo.

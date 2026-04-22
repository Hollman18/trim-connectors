# omron_fins

## Qué es
Conector OT para PLCs Omron que hablan FINS. Está orientado a lectura de áreas de memoria conocidas, no a browse simbólico de tags.

## Decisión de runtime
- **Python**

## Librería elegida
- `fins`

## Por qué esta vía es la más razonable para este repo
La opción más defendible localmente no es reimplementar FINS desde cero. Tampoco tiene sentido vender browse universal que el protocolo no da de forma genérica. Para este repositorio, la mejor decisión es:

- mantener el runtime Python ya usado por otros conectores OT
- usar una librería específica de FINS en vez de raw sockets propios
- cubrir bien `connect`, `test`, `read` y `discover` con alcance honesto
- soportar `udp` y `tcp` cuando la librería instalada lo permita
- dejar como deuda únicamente la validación contra PLC/red reales

## Qué sí cubre esta implementación
- conexión por `host` con `transport = udp|tcp`
- timeout, retries y logging estructurado
- node settings FINS principales:
  - `destination_network`
  - `destination_node`
  - `destination_unit`
  - `source_network`
  - `source_node`
  - `source_unit`
- lectura de áreas conocidas:
  - `CIO`
  - `WR`
  - `HR`
  - `AR`
  - `DM`
  - `EM` con banco explícito
  - `timer`
  - `counter`
- lectura single-point
- lectura por `points`
- lectura por `profiles`
- decodificación tipada:
  - `bool`
  - `uint16`
  - `int16`
  - `uint32`
  - `int32`
  - `float32`
  - `string`
  - `bytes`
- `scale`, `offset`, `engineering_unit`
- `dry_run`
- reconexión ante errores transitorios de lectura

## Qué no cubre y no debe sobreprometer
- browse real de variables simbólicas
- import automático de proyectos CX-Programmer / Sysmac Studio
- escritura
- mapeo automático de bancos/áreas propietarias por modelo
- garantía universal de todos los dialectos/comportamientos de todos los PLC Omron

## Configuración mínima
```json
{
  "host": "192.168.1.50"
}
```

## Configuración recomendada
```json
{
  "host": "192.168.1.50",
  "transport": "udp",
  "port": 9600,
  "destination_network": 0,
  "destination_node": 10,
  "destination_unit": 0,
  "source_network": 0,
  "source_node": 25,
  "source_unit": 0,
  "timeout_seconds": 5,
  "max_retries": 2,
  "byte_order": "big",
  "profiles": {
    "line_1": {
      "domain": "production",
      "points": [
        {"name": "parts_ok", "address": "DM100", "datatype": "uint16"},
        {"name": "temp", "address": "DM110", "datatype": "float32", "engineering_unit": "°C"},
        {"name": "run", "address": "CIO0.01", "datatype": "bool"}
      ]
    }
  }
}
```

## Formatos de dirección soportados
- `DM100`
- `D100`
- `DM100.3`
- `CIO0`
- `CIO0.01`
- `WR10`
- `HR20`
- `AR50`
- `EM0:100`
- forma explícita:
  - `area`
  - `word`
  - `bit` opcional
  - `bank` para `em`

## Ejemplos de lectura
### UInt16
```json
{
  "address": "DM100",
  "datatype": "uint16"
}
```

### Float32
```json
{
  "address": "DM110",
  "datatype": "float32",
  "scale": 0.1,
  "engineering_unit": "bar"
}
```

### Bool
```json
{
  "address": "CIO0.01",
  "datatype": "bool"
}
```

### String fijo
```json
{
  "address": "DM200",
  "datatype": "string",
  "count": 8
}
```

### Points
```json
{
  "points": [
    {"name": "run", "address": "CIO0.01", "datatype": "bool"},
    {"name": "temp", "address": "DM110", "datatype": "float32"},
    {"name": "count_ok", "address": "DM100", "datatype": "uint16"}
  ]
}
```

### Profile
```json
{
  "profile": "line_1"
}
```

## Discover honesto
`discover()` devuelve:
- scope del conector
- transports soportados
- formatos de direccionamiento
- datatypes soportados
- profiles disponibles
- limitaciones reales

No devuelve browse automático de variables porque eso sería engañoso para FINS genérico.

## Errores comunes en entorno real
- `destination_node` incorrecto
- `source_node` no permitido o mal seteado
- puerto/transport equivocados
- PLC no accesible en red
- dirección real distinta a la documentación
- área incorrecta (`DM` vs `CIO` vs `HR`)
- strings o floats con suposición incorrecta del layout real
- banco `EM` no aplicable al modelo real

## Madurez real
Localmente queda en **implemented-v2-hardened**:
- sí está implementado con validación, read paths, perfiles, retries, tests y docs
- no debe llamarse `lab-tested` ni `field-tested` sin evidencia contra PLC o simulador real Omron


## Metadata runtime-facing
Las salidas de `read`, `test` y `discover` ahora exponen además:
- `preflight_summary` con transport, nodos origen/destino, byte order y perfiles configurados
- `profile_summaries` para entender perfiles disponibles sin inspeccionar config cruda
- `query_trace` en lecturas single/points para ver área, banco, word ranges y agrupación efectiva

Esto sirve para trazabilidad local y debugging del runtime. No equivale a browse simbólico ni a validación real contra PLC de planta.

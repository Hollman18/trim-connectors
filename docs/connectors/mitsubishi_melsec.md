# mitsubishi_melsec

## Qué es
Conector OT para PLCs Mitsubishi MELSEC expuestos por **MC Protocol** sobre Ethernet. Está orientado a lectura de dispositivos/memorias conocidas (`D`, `ZR`, `R`, `W`, `M`, `X`, `Y`, etc.), no a browse semántico universal de tags.

## Decisión de runtime
- **Python**

## Librería elegida
- `pymcprotocol`

## Qué investigué y por qué esta vía es la más razonable
La decisión realista para este repo no es reimplementar MC Protocol desde cero. La vía más razonable localmente es usar una librería específica de Mitsubishi ya existente y endurecerla dentro del contrato común del repo.

Hallazgos clave de la investigación:
- `pymcprotocol` implementa **MC Protocol 3E** y documenta **4E implementado pero no probado upstream**.
- El proyecto documenta soporte práctico para familias **Q / L / QnA / iQ-L / iQ-R**.
- La superficie más útil para este repositorio es lectura TCP de dispositivos conocidos, no browse simbólico ni import automático de proyectos GX Works.
- MC Protocol no ofrece por sí solo un catálogo semántico de variables comparable a APIs más altas; por eso `discover()` debe ser honesto y capability-based.

Por eso, la mejor elección aquí es:
- mantener runtime Python como el resto de conectores OT del repo
- usar `pymcprotocol` en vez de sockets raw propios
- implementar muy bien `connect`, `test`, `read`, `discover`, perfiles y validación
- dejar como única deuda la validación contra PLC/red reales

## Qué sí cubre esta implementación
- conexión TCP por `host` + `port`
- `frame_type = 3e|4e`
- `commtype = binary|ascii`
- `plctype = Q|L|QnA|iQ-L|iQ-R`
- access options MC principales:
  - `network`
  - `pc`
  - `dest_moduleio`
  - `dest_modulesta`
  - `timer_sec`
  - `subheaderserial` para 4E
- timeout, retries y logging estructurado
- lectura single-point
- lectura por `points`
- lectura por `profiles`
- agrupación de lecturas contiguas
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
- metadata de sesión/addressing para trazabilidad runtime-facing
- lectura de bit devices (`M`, `X`, `Y`, etc.)
- lectura de bits dentro de word devices vía máscara, por ejemplo `D100.3`

## Qué no cubre y no debe sobreprometer
- browse real de tags simbólicos de GX Works
- import automático de proyectos GX Works2/GX Works3
- escritura
- autodetección universal de topología Mitsubishi en planta
- garantía universal de todos los device families/quirks de todos los CPUs y módulos Ethernet
- validación real de 4E en campo sin evidencia externa adicional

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
  "port": 1025,
  "frame_type": "3e",
  "commtype": "binary",
  "plctype": "Q",
  "network": 0,
  "pc": 255,
  "dest_moduleio": 1023,
  "dest_modulesta": 0,
  "timer_sec": 5,
  "timeout_seconds": 5,
  "max_retries": 2,
  "byte_order": "little",
  "word_swap": false,
  "profiles": {
    "line_1": {
      "domain": "production",
      "points": [
        {"name": "parts_ok", "address": "D100", "datatype": "uint16"},
        {"name": "pressure", "address": "D200", "datatype": "float32", "engineering_unit": "bar"},
        {"name": "run", "address": "M100", "datatype": "bool"},
        {"name": "alarm", "address": "D300.3", "datatype": "bool"}
      ]
    }
  }
}
```

## Formatos de dirección soportados
### Word devices
- `D100`
- `ZR1000`
- `R500`
- `W100`
- `SD200`
- `TN10`
- `CN5`

### Bit devices
- `M100`
- `X0x1A`
- `Y0x20`
- `B0x30`
- `L100`
- `F20`
- `SM100`

### Bits sobre word devices
- `D100.3`
- `W0x20.7`

### Forma explícita
```json
{
  "device": "D",
  "number": 100,
  "datatype": "uint16"
}
```

Con bit explícito:
```json
{
  "device": "D",
  "number": 100,
  "bit": 3,
  "datatype": "bool"
}
```

## Ejemplos de lectura
### UInt16
```json
{
  "address": "D100",
  "datatype": "uint16"
}
```

### Float32
```json
{
  "address": "D200",
  "datatype": "float32",
  "engineering_unit": "°C"
}
```

### Bool en bit device
```json
{
  "address": "M100",
  "datatype": "bool"
}
```

### Bool en bit de word device
```json
{
  "address": "D300.3",
  "datatype": "bool"
}
```

### String fijo
```json
{
  "address": "D400",
  "datatype": "string",
  "count": 8
}
```

### Lectura por points
```json
{
  "points": [
    {"name": "run", "address": "M100", "datatype": "bool"},
    {"name": "temp", "address": "D200", "datatype": "float32"},
    {"name": "count_ok", "address": "D100", "datatype": "uint16"}
  ]
}
```

### Lectura por profile
```json
{
  "profile": "line_1"
}
```

## Discover honesto
`discover()` devuelve:
- scope del conector
- frames soportados
- formatos de direccionamiento
- datatypes soportados
- profiles disponibles
- limitaciones reales
- `cpu_info` si el PLC responde a `read_cputype()`

No vende browse automático de tags porque eso sería engañoso para MC Protocol puro.

## Errores comunes en entorno real
- puerto MC Protocol no habilitado en el PLC o módulo Ethernet
- `network`, `pc`, `dest_moduleio` o `dest_modulesta` incorrectos
- uso de `ascii` cuando el PLC espera `binary`, o viceversa
- endpoint real inaccesible desde la red donde corre el conector
- `device`/dirección real distinta a la documentación disponible
- asumir endian/layout de `float32` o `string` incorrecto para el mapa real
- usar 4E en un entorno donde solo 3E fue realmente validado

## Madurez real
Localmente queda en **implemented-v2-hardened**:
- sí está implementado con validación, read paths, perfiles, retries, docs y tests locales
- sí delimita honestamente alcance y límites del protocolo
- no debe llamarse `lab-tested` ni `field-tested` sin evidencia contra PLC Mitsubishi real o simulador/equipo equivalente

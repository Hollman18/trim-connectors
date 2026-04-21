# siemens_s7

Conector OT nativo para Siemens S7 vía **python-snap7**.

## Decisión técnica

Se eligió **Python + python-snap7** porque en este repo:

- ya existe estrategia de conectores OT nativos en Python
- `python-snap7` es la opción práctica para acceso S7 bruto sobre TCP/102
- permite cubrir localmente `connect`, `test`, `read` y un `discover` honesto sin depender de TIA Portal ni de un PLC real

## Alcance real

### Sí cubre

- conexión por `host` + `rack` + `slot` + `port`
- `dry_run` útil
- lectura por dirección S7 conocida
- lectura tipada:
  - `bool`
  - `uint8` / `int8`
  - `uint16` / `int16`
  - `uint32` / `int32`
  - `uint64` / `int64`
  - `float32` / `real`
  - `float64` / `lreal`
  - `char`
  - `string` (`plain` y `s7`)
  - `bytes`
- lectura individual o por lista de `points`
- `profiles` en config para agrupar tags/direcciones conocidas
- reintentos y reconexión en fallos transitorios
- metadata de prueba/conexión cuando la librería y el PLC lo exponen

### No cubre automáticamente

- browse real de tags simbólicos desde el PLC
- descubrimiento automático de DBs/offsets/estructuras
- lectura de DBs optimizados solo por símbolo
- resolución automática de ingeniería TIA Portal
- permisos/seguridad reales del PLC

## Formatos de dirección soportados

- `DB1.DBX0.0`
- `DB1.DBB2`
- `DB1.DBW4`
- `DB1.DBD8`
- `I0.0`, `Q0.0`, `M10.1`
- `IB0`, `QB2`, `MB4`
- `IW0`, `QW2`, `MW4`
- `ID0`, `QD4`, `MD8`
- `T5`, `C3`

También se puede usar forma explícita:

```json
{
  "area": "db",
  "db_number": 1,
  "start": 4,
  "datatype": "real"
}
```

## Ejemplos

### Dry run

```bash
python3 scripts/test_connector.py --connector siemens_s7 --dry-run
python3 scripts/test_connector.py --connector siemens_s7 --dry-run --read --query-json '{"address":"DB1.DBD4","datatype":"real"}'
```

### Lectura simple

```json
{
  "address": "DB1.DBX0.0",
  "datatype": "bool",
  "domain": "production"
}
```

```json
{
  "address": "DB1.DBD4",
  "datatype": "real",
  "engineering_unit": "°C"
}
```

### String S7

`STRING[N]` de Siemens ocupa `N + 2` bytes: primer byte = longitud máxima, segundo byte = longitud actual.

```json
{
  "address": "DB1.DBB20",
  "datatype": "string",
  "string_format": "s7",
  "count": 12
}
```

### Points mode

```json
{
  "points": [
    {"name": "run", "address": "DB1.DBX0.0", "datatype": "bool"},
    {"name": "temp", "address": "DB1.DBD4", "datatype": "real", "engineering_unit": "°C"},
    {"name": "pieces", "address": "DB1.DBW8", "datatype": "uint16"}
  ]
}
```

### Profile mode

Config:

```json
{
  "host": "192.168.1.10",
  "rack": 0,
  "slot": 1,
  "profiles": {
    "line_1": {
      "domain": "production",
      "points": [
        {"name": "run", "address": "DB1.DBX0.0", "datatype": "bool"},
        {"name": "temp", "address": "DB1.DBD4", "datatype": "real"}
      ]
    }
  }
}
```

Read:

```json
{
  "profile": "line_1"
}
```

## S7-1200 / S7-1500: limitaciones reales

En S7-1200 y S7-1500 la conectividad S7 cruda suele depender de la configuración real del CPU/proyecto, por ejemplo:

- acceso por red habilitado
- permisos compatibles con cliente externo
- GET/PUT o mecanismo equivalente permitido según CPU/firmware/política
- DB no optimizado o direccionamiento compatible con offsets absolutos

Si el PLC usa DB optimizado y solo se trabaja con símbolos, este conector **no puede inventar offsets reales**.

## Qué queda necesariamente pendiente de entorno real

- IP/host real del PLC
- `rack` / `slot` correctos
- direcciones reales (`DB`, offset, bits, strings, timers, counters)
- validación de permisos y settings del CPU
- validación de qué offsets/DBs están realmente accesibles

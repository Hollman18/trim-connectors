# Siemens S7

## Qué implementa este conector

Conector OT nativo para PLCs Siemens SIMATIC S7 usando **python-snap7** como vía pragmática de acceso local.

Estado del trabajo en este repo:

- `connect`: sí
- `test`: sí
- `read`: sí
- `discover`: sí, pero **honesto y limitado**
- `profiles`: sí
- `dry_run`: sí
- errores estructurados / retries / reconexión: sí
- metadata de sesión/addressing para trazabilidad runtime-facing: sí
- tests locales: sí

## Runtime elegido

**Python**.

### Por qué

- el repo ya está organizado alrededor de conectores Python
- `python-snap7` es la opción razonable para S7 nativo sin introducir un runtime ajeno al repositorio
- permite acceso a áreas S7 clásicas (`DB`, `I`, `Q`, `M`, `T`, `C`) y extraer identidad básica del CPU cuando la librería/entorno lo permiten
- deja la deuda real donde debe quedar: PLC, direcciones, rack/slot y permisos

## Alcance técnico real

### CPUs/escenarios razonablemente apuntados

- S7-300
- S7-400
- S7-1200
- S7-1500

### Qué significa realmente “apuntados”

Se cubre la ruta de acceso **por memoria/dirección conocida** usando S7comm/TCP 102. Eso es lo realista para un conector genérico local.

### Casos que sí están cubiertos localmente

- conectar a `host:102` con `rack` y `slot`
- leer direcciones conocidas
- decodificar tipos básicos y strings
- agrupar lecturas contiguas en `points`
- usar perfiles predefinidos para líneas/máquinas conocidas
- soportar reintento/reconexión ante fallo transitorio

### Casos que no se reclaman

- navegación automática de tags simbólicos del proyecto TIA
- descubrimiento real de DBs/offsets sin mapa conocido
- compatibilidad garantizada con cualquier setting de seguridad S7-1200/1500
- acceso garantizado a DBs optimizados por símbolo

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

## Datatypes soportados

- `bool`
- `uint8`, `int8`, `char`
- `uint16`, `int16`, `word`
- `uint32`, `int32`, `dword`
- `uint64`, `int64`
- `float32` / `real`
- `float64` / `lreal`
- `string`
- `bytes`

## Discover: qué hace y qué no hace

`discover()` devuelve:

- alcance soportado
- formatos de dirección válidos
- perfiles disponibles
- limitaciones reales del stack
- identidad básica del CPU cuando existe conexión live y la librería la expone

No hace browse mágico del PLC porque eso sería una afirmación falsa para S7 genérico sin proyecto de ingeniería.

## Riesgos y límites reales

### S7-1200 / S7-1500

Muchos problemas reales en estas familias no son de código local sino de entorno:

- acceso externo deshabilitado
- restricciones de partner access / GET-PUT / equivalent setting según firmware
- DB optimizado sin offsets absolutos útiles
- permisos insuficientes
- segmentación/firewall industrial

### Por eso este conector queda localmente “duro”, pero no validado en campo

A nivel repo quedó implementado y testeado localmente. Lo que falta ya no es diseño base, sino validación contra un PLC real.

## Ejemplo de connect

```json
{
  "host": "192.168.1.10",
  "port": 102,
  "rack": 0,
  "slot": 1,
  "timeout_seconds": 10,
  "max_retries": 2
}
```

## Ejemplo de read simple

```json
{
  "address": "DB1.DBD4",
  "datatype": "real",
  "engineering_unit": "°C",
  "domain": "production"
}
```

## Ejemplo de points

```json
{
  "points": [
    {"name": "run", "address": "DB1.DBX0.0", "datatype": "bool"},
    {"name": "temp", "address": "DB1.DBD4", "datatype": "real"},
    {"name": "count_ok", "address": "DB1.DBW8", "datatype": "uint16"}
  ]
}
```

## Ejemplo de string S7

```json
{
  "address": "DB1.DBB20",
  "datatype": "string",
  "string_format": "s7",
  "count": 12
}
```

## Pendiente solo por entorno real

- PLC accesible en red
- `rack` y `slot` correctos
- mapa de direcciones/tags real
- DBs realmente accesibles
- ajustes de seguridad y permisos compatibles
- evidencia contra S7-1200/1500 real con firmware real

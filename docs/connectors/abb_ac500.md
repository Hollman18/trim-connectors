# abb_ac500

- Category: plc
- Runtime: python
- Status: implemented-locally-hardened
- Auth: ip_port
- Recommended library: pymodbus
- Covered transport: Modbus TCP
- Supplemental metadata path: CSV/JSON register catalog

## Resumen ejecutivo
El conector `abb_ac500` quedó implementado de forma **seria y honesta** para **ABB AC500 expuesto por Modbus TCP**. Se añadió soporte a **catálogo CSV/JSON de registros**, **profiles**, lecturas agrupadas, decodificación de tipos comunes (`uint16/int16/uint32/int32/float32/uint64/int64/float64/string/bool`), `dry_run`, preflight útil y errores estructurados.

## Decisión técnica
Se eligió **Modbus TCP** como capa runtime-facing principal porque es la vía más portable y verificable localmente para AC500 en este repo. No se finge browse simbólico universal: eso depende del proyecto real y del mapa de registros exportado por planta.

## Cobertura actual
- conexión Modbus TCP
- `test`, `read`, `discover`
- lectura por `address`
- lectura por `tag`/`name` usando catálogo
- `profiles` con listas validadas de puntos
- agrupación de lecturas contiguas para bajar round-trips
- metadata runtime-facing: `preflight_summary`, `query_trace`, `record_count`, `profile_summaries`
- `partial` cuando algunos grupos fallan y otros no
- `dry_run`

## Lo que NO cubre
- browse simbólico universal del PLC
- parsing nativo de proyectos ABB / ingeniería
- escrituras, force, comandos o cambios de programa
- validación de mapa de registros real sin catálogo o PLC real

## Configuración mínima
```json
{
  "host": "10.0.0.5"
}
```

## Configuración típica
```json
{
  "host": "10.0.0.5",
  "port": 502,
  "unit": 1,
  "address_base": "zero",
  "register_catalog_path": "/data/ac500-registers.csv",
  "profiles": {
    "line_a": {
      "domain": "production",
      "points": [
        {"name": "ok_count", "function": "holding", "address": 30, "datatype": "uint16"},
        {"name": "ng_count", "function": "holding", "address": 31, "datatype": "uint16"}
      ]
    }
  }
}
```

## Ejemplo de catálogo CSV
```csv
name,tag,address,function,datatype,engineering_unit,controller,area,description,domain
motor_speed,MOTOR_SPEED,100,holding,float32,rpm,CPU1,LineA,Motor speed,production
run_fb,RUN_FB,200,coil,bool,,CPU1,LineA,Run feedback,production
```

## Ejemplo de read por tag
```json
{
  "tag": "MOTOR_SPEED"
}
```

## Ejemplo de read por profile
```json
{
  "profile": "line_a"
}
```

## Pendientes reales
- PLC AC500 real
- unit/slave id real
- mapa de registros real y convenciones de endianess del proyecto
- validación de tags/datatypes con equipo real

## Estado final de madurez
**implemented-locally-hardened**

Honestamente: quedó fuerte a nivel local, pero la validación final sigue siendo de campo.
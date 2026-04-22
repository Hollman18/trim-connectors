# EtherNet/IP / Allen-Bradley

## Qué es
Conector Trim para PLCs Allen-Bradley / Rockwell sobre EtherNet/IP, orientado a lectura de tags en familias Logix mediante `pycomm3`.

## Por qué importa
- muy común en plantas con ControlLogix, CompactLogix y parte del ecosistema Rockwell
- útil para producción, estados, contadores, señales discretas y variables de proceso
- suele requerir más cuidado que Modbus porque aquí sí hay descubrimiento/tag upload y routing CIP real

## Runtime decidido
- **Python**

## Librería principal
- `pycomm3`

## Decisión honesta sobre `pycomm3`
`pycomm3` sigue siendo la opción más práctica para Logix dentro del stack actual de Trim, pero hay que tratarla con cautela real:
- upstream declara explícitamente que **ya no tiene desarrollo activo**
- upstream declara soporte oficial de Python **3.6.1 a 3.10**
- upstream además indica que la librería se entrega **"as is"** y que no debe ser la única base de confianza para sistemas críticos

Conclusión de madurez: **utilizable, pero con compatibilidad guardada y validación obligatoria en runtime real**. No hay base honesta para venderlo como conector totalmente certificado de campo solo por pasar unit tests.

## ¿Hay alternativa real a `pycomm3`?
Corta: **no hay hoy una sustitución claramente superior y drop-in para este conector tal como está planteado**.

Lo razonable hoy es:
- **`pylogix`**: alternativa parcial y legítima para Rockwell/Logix, sobre todo en lecturas/escrituras básicas; pero no aparece como reemplazo limpio del comportamiento actual centrado en `LogixDriver`, upload de tags y catálogo cargado en memoria
- **`cpppo`**: útil como toolkit/simulador EtherNet/IP/CIP de nivel más bajo, pero no como swap directo para el flujo actual de Trim
- **reescritura propia o wrapper CIP más bajo nivel**: posible, pero sería más costoso y de más riesgo que endurecer el conector actual

Conclusión operativa: **seguir con `pycomm3`, pero con caveats muy visibles y sin sobrerrepresentar su madurez**.

## Tipo de autenticación
- `ip_port`

## Qué puede leer
- tags simples (`MyTag`)
- atributos de estructuras (`MyTimer.ACC`)
- tags program-scoped (`Program:MainProgram.Counter`)
- lecturas multi-tag en una sola llamada del conector

## Configuración mínima
```json
{
  "host": "192.168.1.10"
}
```

## Configuración ampliada
```json
{
  "host": "192.168.1.10",
  "slot": 0,
  "path": "192.168.1.10/0",
  "port": 44818,
  "timeout_seconds": 10,
  "init_tags": true,
  "init_program_tags": true,
  "tag_namespace_filter": "",
  "max_read_tags": 32,
  "vendor": "rockwell",
  "dry_run": false
}
```

### Notas de config importantes
- `path` permite pasar una ruta CIP completa soportada por `pycomm3`; si existe, tiene prioridad sobre `host + slot`
- `port` se valida y queda expuesto en metadata, pero el comportamiento final de transporte depende de la semántica interna de `pycomm3`
- `max_read_tags` limita el tamaño de una lectura multi-tag para evitar requests accidentales demasiado grandes o ruidosos
- `init_tags=true` sigue siendo el default porque `LogixDriver.read()` depende de definiciones de tags cargadas
- en PLCs grandes conviene probar `init_program_tags=false` para bajar el coste de conexión si no necesitas tags program-scoped

## Consulta de lectura mínima
```json
{
  "tag": "MyDint",
  "domain": "production"
}
```

## Consulta multi-tag
```json
{
  "tags": [
    "Program:MainProgram.Counter",
    "MyTimer.ACC",
    "Local:1:I.Data.0"
  ],
  "domain": "maintenance"
}
```

## Requisitos de red
- TCP/44818
- reachability desde el host donde corre el conector
- si el PLC está detrás de chasis/routing, definir `slot` o `path` correcto
- permisos de upload/lectura suficientes en el controlador

## Ejemplo desde OpenClaw
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector ethernet_ip --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/validate_schema.py --connector ethernet_ip
python3 -m unittest tests.unit.test_ethernet_ip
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

Dentro de `data.metadata`, este conector deja visibles en banda:
- `preflight_summary`
- `stack_risk`
- `library_alternatives`
- `maturity`
- `runtime_warning` cuando aplica
- `query_support`

Cada record de lectura retorna como mínimo:
- `name`
- `tag`
- `requested_tag`
- `value`
- `type`
- `quality`
- `ok`
- `error` (solo cuando falla ese tag)

## Qué endurecí en esta versión
- validación explícita de `timeout_seconds`, `port`, `slot`, `domain` y `max_read_tags`
- coerción booleana estricta para `dry_run`, `init_tags` e `init_program_tags` evitando errores tipo `"false" -> True`
- soporte para `path` completo además de `host/slot`
- metadata consistente de `connection_path`, `driver_version`, `runtime_warning`, `preflight_summary`, `stack_risk`, evaluación de alternativas y una evaluación explícita de `maturity`
- reconexión única cuando una sesión ya abierta cae durante `read()`
- normalización más estricta de resultados vacíos o parciales de `pycomm3`
- deduplicación de tags repetidos dentro de una misma query para evitar ruido accidental
- clasificación más honesta de errores cuando todos los tags fallan por inexistencia
- payload de error enriquecido con records/tag_errors/metadata cuando todos los tags fallan
- `test()` devuelve el último error de conexión estructurado en vez de un genérico opaco
- discovery incluye preflight runtime-facing, caveats de runtime, soporte de query y límites reales de descubrimiento

## Qué hace `test()`
Cuando hay conexión real, agrega metadata útil del PLC si `pycomm3` la expone:
- `product_name`
- `product_type`
- `vendor`
- `serial`
- `name`
- `keyswitch`
- `revision`
- `tag_count`
- `driver_version`
- `connection_path`
- `preflight_summary`
- `runtime_warning` (solo cuando aplica)

## Descubrimiento (`discover`)
- sin conexión: devuelve hints honestos, preflight advisory y limitaciones operativas
- con conexión: devuelve metadata del controlador y una muestra truncada del catálogo de tags cargado por `pycomm3`
- el conector no intenta browse agresivo de red por defecto porque el método base no recibe parámetros y ese comportamiento puede ser ruidoso en OT
- el scope honesto de discover conectado es **`cached_uploaded_tag_catalog`**, no un inventario total del universo EtherNet/IP

## Limitaciones reales de la librería actual
- `pycomm3` indica en su README que **ya no tiene desarrollo activo**
- el README upstream declara soporte oficial de Python **3.6.1 a 3.10**, así que en Python 3.11+ hay riesgo de compatibilidad
- `read()` en `LogixDriver` depende de tener cargadas definiciones de tags; por eso el connect real usa `init_tags=true` por defecto
- el upload de tags puede ser costoso en controladores grandes
- discovery/browse depende de permisos del PLC y de soporte real del equipo/firmware
- no todas las variantes Allen-Bradley se comportan igual: Micro800, rutas CIP complejas y estates mixtos requieren validación real en campo

## Errores comunes
- host/slot/path incorrecto
- PLC no alcanzable o TCP/44818 bloqueado
- `pycomm3` no instalado en el runtime
- incompatibilidad de versión Python/runtime con la librería
- tags inexistentes o con external access restringido
- upload de tags demasiado pesado para el timeout configurado

## Estado real de madurez
- **status del manifest:** `implemented-v2-hardened`
- **implementación:** endurecida y cubierta por unit tests locales más fuertes que la pasada anterior
- **runtime actual del host de desarrollo:** Python 3.12, fuera del rango oficialmente soportado por upstream
- **validación de campo en PLC real:** no evidenciada dentro de este repo
- **metadata de madurez en runtime:** el conector devuelve `data.metadata.maturity` para que el estado guarded no dependa solo de docs humanas
- **veredicto honesto:** `implemented-v2-hardened` sí; **`lab-tested` no**, y mucho menos “production-certified”, porque sigue abierto el riesgo estructural de `pycomm3` + falta evidencia contra PLC real

## Recomendación operativa
Úsalo para Logix cuando se conozcan los tags a leer y se pueda validar el runtime real.

Si esto va a producción industrial seria, conviene además:
- fijar una combinación probada de Python y `pycomm3`
- preferir Python 3.10 si se quiere permanecer dentro de soporte upstream documentado
- validar una matriz real de PLC/firmware
- medir tiempos de `connect()` con proyectos grandes
- decidir si `init_program_tags` debe desactivarse en PLCs enormes
- hacer smoke tests reales por familia de PLC antes de declararlo field-tested

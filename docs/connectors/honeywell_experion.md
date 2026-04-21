# honeywell_experion

- Category: plc
- Runtime: python
- Status: implemented-v1-opcua-specialized
- Auth: credentials over OPC UA, with optional anonymous sessions only when the server explicitly allows them
- Recommended library/SDK: asyncua
- Compatibility status: local validated, remote Experion validation pending

## Resumen ejecutivo
`honeywell_experion` ya no queda como skeleton. Se implementó como un conector **real y utilizable localmente** para la familia Honeywell Experion cuando la integración northbound disponible es **OPC UA estándar**.

La decisión importante es esta:
- **sí** cubrimos una vía de integración defendible y común en campo: **Experion expuesto por OPC UA**
- **no** fingimos soporte universal para todas las APIs propietarias, historians, alarm/event buses o herramientas de ingeniería de Experion

Eso deja el conector honesto, mantenible y alineado con el objetivo del repo.

## Qué investigué y cómo decidí
Las rutas plausibles para Honeywell Experion eran, en términos prácticos:

1. **OPC UA northbound**
   - la vía más defendible para lectura estandarizada de puntos/proceso
   - encaja con el runtime Python ya existente
   - permite `connect`, `test`, `read` y `discover` reales sin depender de SDKs propietarios no disponibles localmente
   - es coherente con cómo este repo ya modela otros conectores OT/SCADA

2. **SDK/API propietaria Honeywell**
   - podría existir para casos concretos
   - pero suele depender de versiones/licencias/acceso documental y entorno real
   - localmente habría dejado el conector en deuda fuerte o en un wrapper ficticio

3. **Historian-specific path**
   - útil si el objetivo real fuera historización/reporting
   - pero no es la forma más universal de representar “Honeywell Experion” a nivel de `connect/test/read/discover` en este catálogo
   - además cambia bastante según producto/licencia/despliegue

### Decisión final
Se eligió **Python + asyncua**, reutilizando el runtime endurecido del conector genérico `opcua`, y añadiendo especialización explícita para Honeywell Experion.

## Runtime elegido y por qué
**Python + asyncua**

Porque:
- el repo ya es Python-first
- `asyncua` ya está en `requirements/ot.txt`
- ya existe una base OPC UA fuerte y probada localmente
- reduce deuda y maximiza comportamiento real local
- evita prometer dependencias propietarias no verificables desde este entorno

## Qué parte/familia de Experion cubre realmente
### Cubierto
Este conector cubre **Experion PKS / Experion LX / despliegues server-class adyacentes** cuando exponen una **interfaz OPC UA estándar** utilizable desde Trim.

En otras palabras:
- si el sistema Honeywell presenta un endpoint `opc.tcp://...`
- y los puntos/variables están visibles en su namespace OPC UA
- este conector está diseñado para esa situación

### Fuera de alcance
No cubre automáticamente:
- APIs propietarias de administración/configuración Honeywell
- APIs nativas de historian/reporting
- alarmas/eventos
- comandos/writes/subscriptions
- cualquier interfaz que no sea la exposición northbound OPC UA

## Implementación realizada
### `connect`
- construye o usa `endpoint` OPC UA
- soporta alias razonables de configuración (`server`, `node`, `opcua_endpoint`, `cluster_name`, `system_name`, `plant`)
- valida `experion_family`
- fuerza `integration_mode=opcua`
- hereda auth, seguridad, retry y reconexión de la base OPC UA endurecida
- añade metadatos Honeywell/Experion a `source`

### `read`
- soporta todos los modos del conector OPC UA base
- añade aliases orientados a Experion:
  - `point_name` / `point_names`
  - `point_id` / `point_ids`
- soporta perfiles configurables
- mantiene `partial` cuando algunos puntos fallan y otros no

### `test`
- reutiliza la validación real de la sesión OPC UA
- añade contexto de producto/familia/integration mode
- deja explícito en metadata qué está cubierto y qué queda fuera

### `discover`
- devuelve notas de alcance muy claras
- devuelve resumen de configuración actual
- devuelve preview browse en `dry_run`
- en live usa el browse real del namespace OPC UA

### Config robusta
Campos útiles añadidos/normalizados:
- `experion_family`
- `integration_mode`
- `site`
- `system`
- `cluster`
- `point_namespace_hint`
- aliases de host/endpoint
- profiles con `point_name(s)` y `point_id(s)`

## Archivos tocados
- `connectors/plc/honeywell_experion/connector.py`
- `connectors/plc/honeywell_experion/README.md`
- `connectors/plc/honeywell_experion/config.json`
- `manifests/honeywell_experion.json`
- `docs/connectors/honeywell_experion.md`
- `tests/unit/test_honeywell_experion_connector.py`
- `core/registry.py`

## Ejemplos de configuración
### Mínima
```json
{
  "host": "experion-opcua.local",
  "port": 4840,
  "username": "opcuser",
  "password": "env:HONEYWELL_EXPERION_PASSWORD"
}
```

### Endpoint explícito
```json
{
  "endpoint": "opc.tcp://experion-opcua.local:4840",
  "username": "opcuser",
  "password": "env:HONEYWELL_EXPERION_PASSWORD",
  "experion_family": "experion_pks",
  "site": "Plant-A",
  "system": "Experion-Cluster-1"
}
```

### Secure OPC UA
```json
{
  "endpoint": "opc.tcp://experion-opcua.local:4840",
  "username": "opcuser",
  "password": "env:HONEYWELL_EXPERION_PASSWORD",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der"
}
```

## Ejemplos de query
### Lectura simple
```json
{
  "point_name": "ns=2;s=Area1.Unit101.PV"
}
```

### Lectura múltiple
```json
{
  "point_names": [
    "ns=2;s=Area1.Unit101.PV",
    "ns=2;s=Area1.Unit101.MODE"
  ],
  "domain": "production"
}
```

### Lectura por perfil
```json
{
  "profile": "unit101"
}
```

## Qué pruebas locales corrí
Se añadieron pruebas unitarias que validan:
- normalización de config y aliases Experion
- `connect()` en `dry_run`
- `read()` con aliases `point_name` / `point_names`
- profiles con nomenclatura de puntos Experion
- `test()` con metadata de cobertura
- `discover()` con notas explícitas y preview
- validación de `experion_family`

## Qué queda pendiente SOLO por entorno real
Y solo debería quedar esto:
- endpoint Experion OPC UA real accesible
- credenciales/permisos reales
- certificados y trust chain reales
- node ids / namespaces reales del deployment
- verificar exactamente qué edición/licencia/versión de Experion expone OPC UA en el sistema objetivo

## Estado final de madurez real
**implemented-v1-opcua-specialized**

Lectura honesta del estado:
- ya es un conector funcional localmente
- ya no es un scaffold vacío
- la deuda remanente está correctamente acotada al entorno real
- la cobertura es real, pero **acotada** a la familia/escenario defendible: Experion expuesto por OPC UA

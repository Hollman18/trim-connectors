# aveva_system_platform

- Category: scada
- Runtime: python
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Covered transport: OPC UA
- Supplemental metadata path: CSV/JSON Galaxy attribute catalog export

## Resumen ejecutivo
El conector `aveva_system_platform` quedó implementado localmente de forma **seria, usable y honesta** para el caso más razonable dentro de este repo: **AVEVA System Platform expuesto por una capa northbound OPC UA**, normalmente **OI Gateway** o una infraestructura equivalente.

Además, para capturar el modelo típico de **Galaxy / object / attribute** sin fingir acceso nativo a APIs Windows-only, se añadió soporte a **catálogos CSV/JSON exportados**. Eso permite:
- discovery útil incluso en `dry_run`
- resolución de `attribute_path -> node_id`
- enriquecer lecturas con metadatos como `galaxy`, `object`, `attribute`, `area`, `historized`
- documentar de forma realista el alcance cubierto vs no cubierto

## Qué investigué y cómo decidí
Rutas reales de integración que importan en AVEVA System Platform:

1. **GRAccess / Galaxy API / tooling .NET**
   - Muy real para ingeniería, exploración de Galaxy y objetos.
   - Problema: está acoplado a Windows/.NET/entorno AVEVA real y no es una base portable ni fácilmente validable desde este repo Linux/Python.
   - Además, sirve más para metadata/engineering que como vía universal de lectura online de proceso.
   - Decisión: **no elegida como runtime principal**.

2. **OPC DA / DCOM**
   - Históricamente común en el ecosistema Wonderware/System Platform.
   - Problema: dependencia fuerte de Windows/DCOM, mala portabilidad, validación local pobre aquí.
   - Decisión: **descartada**.

3. **SuiteLink / protocolos legados Wonderware**
   - Reales en despliegues antiguos.
   - Problema: fuerte dependencia del stack AVEVA/Windows y peor mantenibilidad dentro de este repo.
   - Decisión: **descartada**.

4. **AVEVA Historian / SQL / historian APIs**
   - Muy real para históricos y reporting.
   - Problema: no es la ruta universal para connect/test/read/discover de datos vivos de System Platform; además depende mucho de qué atributos están historizados y de la edición/licencia real.
   - Decisión: **no elegida como data path principal** para este conector.

5. **OPC UA expuesto por gateway o capa northbound**
   - Es la vía más portable, estándar y mantenible para este repo.
   - Encaja con el stack Python ya usado por conectores OT/SCADA existentes.
   - Permite `connect`, `test`, `read` y `discover` con semántica clara.
   - Se puede complementar con un catálogo exportado para no perder el modelo Galaxy/object/attribute.
   - Decisión: **vía elegida**.

## Decisión técnica final
### Runtime elegido
**Python + asyncua**

### Por qué
- el repo es Python-first
- ya existe patrón local robusto con conectores OPC UA/SCADA del repo
- `asyncua` permite sesiones OPC UA portables, testeables y mantenibles
- evita casarse con GRAccess o clientes DCOM/SuiteLink Windows-only
- deja la deuda remanente limpia: sólo entorno real, credenciales, endpoints, certificados y naming real

## Cobertura exacta que SÍ tiene
Este conector cubre:
- **AVEVA System Platform leído por OPC UA**
- autenticación opcional por usuario/password cuando el endpoint la soporta
- seguridad OPC UA básica (`security_mode`, `security_policy`, `certificate`/`certificate_path`, `private_key`/`private_key_path`, `server_certificate_path` opcional)
- `discover` por browse OPC UA
- `read` por `node_id`, `node_ids`, `tag`, `tags`, `attribute_path`, `attribute_paths`
- resolución de `attribute_path -> node_id` y `tag -> node_id` mediante catálogo CSV/JSON
- perfiles de lectura (`profiles`)
- `dry_run`
- resultados parciales con error estructurado

## Cobertura exacta que NO tiene
Este conector **no** cubre:
- cliente nativo **GRAccess** o automatización de engineering sobre Galaxy Repository
- cliente nativo **OPC DA/DCOM**
- cliente nativo **SuiteLink**
- consultas directas de **AVEVA Historian** como data path principal
- escritura, comandos, ack, deployment, cambios de templates/instances o ingeniería de objetos
- garantía de compatibilidad con todas las licencias/versiones/topologías AVEVA

## Capacidades implementadas
### `connect`
- acepta `endpoint` o `host` + `port`
- construye `opc.tcp://host:port` cuando no se pasa `endpoint`
- soporta `username` / `password`
- soporta secretos vía `env:`
- soporta `dry_run`
- valida seguridad OPC UA
- carga opcionalmente un catálogo CSV/JSON de Galaxy attributes
- usa retry policy común del core para la conexión live

### `test`
- valida sesión activa
- consulta namespaces cuando el cliente lo soporta
- inspecciona el nodo `Objects`
- informa cuántos registros hay en el catálogo cargado
- devuelve metadata diagnóstica útil

### `read`
- soporta:
  - `node_id`
  - `node_ids`
  - `tag`
  - `tags`
  - `attribute_path`
  - `attribute_paths`
  - `profile`
- aplica límite `read_max_nodes`
- resuelve por catálogo si existe
- serializa valores y timestamps a JSON
- devuelve `partial` si algunos nodos fallan y otros no
- enriquece records con metadatos `galaxy`, `object`, `attribute`, `area`, `historized`

### `discover`
- devuelve notas explícitas sobre alcance y límites
- muestra preview del catálogo si existe
- hace browse del árbol OPC UA desde `Objects`
- limita profundidad y cardinalidad (`discover_max_depth`, `discover_max_nodes`)
- devuelve preview estructurado con `node_id`, nombres, path, clase y cantidad de hijos

## Configuración
### Mínima
```json
{
  "host": "system-platform-gateway.local"
}
```

### Típica
```json
{
  "endpoint": "opc.tcp://system-platform-gateway.local:4840",
  "username": "operator",
  "password": "env:AVEVA_SYSTEM_PLATFORM_PASSWORD",
  "discover_max_depth": 2,
  "discover_max_nodes": 100,
  "read_max_nodes": 50,
  "tag_catalog_path": "/data/aveva-system-platform-catalog.csv",
  "galaxy_name": "MainGalaxy"
}
```

### Con seguridad OPC UA
```json
{
  "endpoint": "opc.tcp://system-platform-gateway.local:4840",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/client-cert.der",
  "private_key_path": "/path/client-key.pem",
  "server_certificate_path": "/path/server.der"
}
```

### Ejemplo de catálogo CSV
```csv
galaxy,area,object,attribute_name,attribute_path,node_id,description,historized
MainGalaxy,Area1,Pump101,Speed,Area1.Pump101.Speed,ns=2;s=Area1.Pump101.Speed,Pump speed,true
MainGalaxy,Area1,Pump101,Run,Area1.Pump101.Run,ns=2;s=Area1.Pump101.Run,Pump run,false
```

### Ejemplo de `read()` por `attribute_path`
```json
{
  "attribute_paths": [
    "Area1.Pump101.Speed",
    "Area1.Pump101.Run"
  ]
}
```

Si el catálogo contiene esas rutas, el conector resolverá automáticamente sus `node_id`. Si no, usa el valor recibido como fallback de `node_id`, lo cual permite probar against naming directo del endpoint OPC UA.

## Errores y comportamiento operativo
- si no hay conexión activa: `not_connected`
- si la configuración es inválida: `config_error`
- si algunos nodos fallan y otros no: `status = partial` con `partial_read`
- si la seguridad OPC UA está habilitada sin cert/key: error de configuración
- si el catálogo no existe o tiene formato inválido: error de configuración

## Qué queda pendiente SOLO por entorno real
Lo único pendiente al final es validar contra un entorno real AVEVA System Platform:
- endpoint OPC UA real
- gateway/capa northbound real
- credenciales reales
- certificados reales si aplica
- naming real de Galaxy/objects/attributes
- tags/node ids reales
- confirmar si el cliente necesita además un conector separado para Historian o GRAccess/engineering

## Estado final de madurez real
**implemented-locally-hardened**

Interpretación honesta:
- sí: está implementado localmente con `connect/test/read/discover`, perfiles, retries, docs y tests
- sí: la deuda restante está aislada al entorno real AVEVA
- no: aún no está validado contra una instalación System Platform real con gateway/licencias/certificados reales

## Archivos clave
- código: `connectors/scada/aveva_system_platform/connector.py`
- config: `connectors/scada/aveva_system_platform/config.json`
- manifest: `manifests/aveva_system_platform.json`
- tests: `tests/unit/test_aveva_system_platform_connector.py`

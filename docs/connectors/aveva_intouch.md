# aveva_intouch

- Category: scada
- Runtime: python
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Covered transport: OPC UA
- Supplemental metadata path: CSV/JSON tag catalog export

## Resumen ejecutivo
El conector `aveva_intouch` quedó implementado de forma **honesta y usable** como integración de **AVEVA / Wonderware InTouch expuesto por una capa OPC UA**. En la práctica, eso suele significar una exposición northbound mediante **AVEVA OI Gateway**, un gateway/servidor complementario o una arquitectura equivalente que haga visibles los tags de InTouch como nodos OPC UA.

Además, para maximizar valor local sin inventar cobertura que no podamos certificar aquí, se añadió soporte a **catálogos de tags exportados en CSV o JSON**. Eso permite:
- discovery útil sin depender 100% del browse remoto
- resolución de `tag -> node_id`
- mejor documentación/diagnóstico del modelo de datos esperado

## Qué investigué y cómo decidí
Al estudiar InTouch/Wonderware, las rutas reales de integración que importan son estas:

1. **OPC DA / DCOM**
   - Muy común históricamente en Wonderware/InTouch.
   - Problema: es fuertemente Windows/COM/DCOM, difícil de implementar y validar de forma portable en este repo Linux/Python.
   - Decisión: **no elegida** como runtime principal.

2. **SuiteLink / DDE**
   - También muy ligada al ecosistema Wonderware clásico.
   - Problema: acoplamiento alto al stack Windows y baja portabilidad.
   - Decisión: **no elegida**.

3. **AVEVA Historian / SQL / export / point lists**
   - Realista para históricos y algunas integraciones empresariales.
   - Problema: depende muchísimo de producto exacto, licencias, esquema real, qué se historiza y cómo está desplegado. No sirve como ruta universal de “leer InTouch online”.
   - Decisión: **no elegida como data path principal**, pero sí se tomó la idea de soportar **catálogos exportados** para enriquecer discovery y mapeos.

4. **APIs propietarias / .NET / runtime interno**
   - Pueden existir para variantes o tooling concretos.
   - Problema: cobertura desigual, dependencia de Windows, difícil validación local y poca mantenibilidad aquí.
   - Decisión: **descartada**.

5. **OPC UA expuesto por capa de integración**
   - Es la ruta más estándar, portable y mantenible para este repo.
   - Encaja con el stack Python existente y con otros conectores OT/SCADA ya implementados.
   - Permite `connect`, `test`, `read` y `discover` con buena semántica.
   - Decisión: **vía elegida**.

## Decisión técnica final
### Runtime elegido
**Python + asyncua**

### Por qué
- el repositorio es Python-first
- ya existe patrón probado en otros conectores OPC UA/SCADA del repo
- `asyncua` permite sesiones OPC UA portables y testeables localmente
- evita casarse con OPC DA/DCOM o runtimes Windows-only
- deja una deuda final limpia: sólo falta el entorno AVEVA real

## Cobertura exacta que SÍ tiene
Este conector cubre:
- **AVEVA / Wonderware InTouch leído por OPC UA**
- autenticación básica por usuario/password cuando el endpoint la soporta
- configuración básica de seguridad OPC UA (`security_mode`, `security_policy`, `certificate`/`certificate_path`, `private_key`/`private_key_path`, `server_certificate_path` opcional)
- `discover` por browse OPC UA
- `read` por `node_id`, `node_ids`, `tag`, `tags`
- resolución de tags con ayuda de un **catálogo exportado CSV/JSON**
- `dry_run` útil para validación local y pruebas unitarias
- perfiles de consulta (`profiles`)

## Cobertura exacta que NO tiene
Este conector **no** cubre:
- cliente nativo **OPC DA/DCOM**
- cliente nativo **SuiteLink** o **DDE**
- acceso directo al runtime/script interno de InTouch
- consultas SQL específicas de **AVEVA Historian**
- alarmas, comandos, ack, escritura de consignas, recetas o ingeniería
- garantía de compatibilidad con todas las ediciones/licencias/versiones AVEVA/Wonderware

## Capacidades implementadas
### `connect`
- acepta `endpoint` o `host` + `port`
- construye `opc.tcp://host:port` cuando no se pasa `endpoint`
- soporta `username` / `password`
- soporta secretos vía `env:`
- soporta `dry_run`
- valida seguridad OPC UA
- carga opcionalmente un catálogo de tags CSV/JSON
- prepara source metadata consistente
- usa el retry policy común del core para la conexión

### `test`
- valida que exista sesión activa
- intenta consultar namespaces cuando el cliente lo soporta
- inspecciona el nodo `Objects`
- informa cuántos registros hay en el catálogo cargado
- devuelve metadata diagnóstica útil

### `read`
- soporta:
  - `node_id`
  - `node_ids`
  - `tag`
  - `tags`
  - `profile`
- aplica límite `read_max_nodes`
- resuelve `tag -> node_id` usando catálogo si existe
- serializa tipos/timestamps a JSON
- devuelve `partial` si algunos nodos fallan y otros no
- soporta `dry_run`

### `discover`
- devuelve notas explícitas sobre alcance y límites
- muestra preview del catálogo si existe
- hace browse del árbol OPC UA desde `Objects`
- limita profundidad y cardinalidad (`discover_max_depth`, `discover_max_nodes`)
- devuelve `node_id`, browse name, display name, path, node class y número de hijos

## Configuración
### Mínima
```json
{
  "host": "intouch-gateway.local"
}
```

### Típica
```json
{
  "endpoint": "opc.tcp://intouch-gateway.local:4840",
  "username": "operator",
  "password": "env:INTOUCH_PASSWORD",
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25,
  "tag_catalog_path": "/data/intouch-tags.csv"
}
```

### Con seguridad OPC UA
```json
{
  "endpoint": "opc.tcp://intouch-gateway.local:4840",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/client-cert.der",
  "private_key_path": "/path/client-key.pem",
  "server_certificate_path": "/path/server.der"
}
```

### Ejemplo de catálogo CSV
```csv
tag,node_id,description,area,topic
Area1.Pump101.Speed,ns=2;s=Area1.Pump101.Speed,Speed tag,Area1,TopicA
Area1.Pump101.Run,ns=2;s=Area1.Pump101.Run,Run tag,Area1,TopicA
```

### Ejemplo de `read()` por tag
```json
{
  "tags": [
    "Area1.Pump101.Speed",
    "Area1.Pump101.Run"
  ]
}
```

Si el catálogo contiene esos tags, el conector resolverá automáticamente sus `node_id`. Si no, usa el valor recibido como `node_id` de fallback.

## Errores y comportamiento operativo
- si no hay conexión activa: `not_connected`
- si la configuración es inválida: `config_error`
- si algunos nodos fallan y otros no: `status = partial` con `partial_read`
- si la seguridad OPC UA está habilitada sin cert/key: error de configuración
- si el catálogo no existe o tiene formato inválido: error de configuración

## Qué queda pendiente SOLO por entorno real
Lo único pendiente al final es validar contra un entorno real AVEVA/Wonderware:
- endpoint OPC UA real
- gateway/capa real que exponga datos InTouch
- credenciales reales
- certificados reales, si aplica
- `node_id` y tags reales
- confirmar edición/licencia/versión exacta del despliegue
- confirmar si el cliente necesita además historización específica en conector aparte

## Estado final de madurez real
**implemented-locally-hardened**

Interpretación honesta:
- sí: está implementado localmente, cubre connect/test/read/discover, tiene tests útiles y documentación clara
- sí: la deuda remanente está aislada al entorno real AVEVA/InTouch
- no: todavía no está validado contra una instalación InTouch real con gateway/licencia reales

## Archivos clave
- código: `connectors/scada/aveva_intouch/connector.py`
- config: `connectors/scada/aveva_intouch/config.json`
- manifest: `manifests/aveva_intouch.json`
- tests: `tests/unit/test_aveva_intouch_connector.py`

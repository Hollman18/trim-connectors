# emerson_deltav

- Category: scada
- Status: implemented-v2-hardened
- Runtime: python
- Covered transport: OPC UA
- Recommended library: asyncua

## Qué investigué y decisión de integración
Para DeltaV las rutas reales razonables son estas:

1. **OPC DA/DCOM clásico**
   - históricamente muy común en DeltaV y en su ecosistema
   - mala opción para este repo porque nos ata a Windows/DCOM/COM y es poco validable localmente en este entorno Python/Linux

2. **Historian / bases / ODBC / capas propietarias**
   - posibles en despliegues concretos (Continuous Historian, Event Chronicle, Batch/Reporting, exportaciones)
   - demasiado variables por versión/licencia/topología
   - no hay una API northbound estable y portable que merezca vender como cobertura genérica del conector

3. **OPC UA directo o vía gateway/túnel desde el stack OPC clásico**
   - es la vía más portable, testeable localmente y coherente con otros conectores OT/SCADA del repo
   - permite cubrir connect/test/read/discover con credenciales, seguridad, browse y resolución de tags sin bloquearse en DCOM

**Decisión final:** este conector implementa **Emerson DeltaV expuesto por OPC UA**, ya sea:
- por endpoint OPC UA directo del entorno DeltaV, o
- por gateway/túnel/capa de integración que traduzca la superficie DeltaV clásica a OPC UA.

Eso es la cobertura seria y defendible para este repo.

## Qué cubre realmente
- connect/test/read/discover sobre OPC UA
- auth por username/password cuando el servidor lo expone
- seguridad OPC UA con certificado/clave opcionales
- lectura de valores actuales por `node_id` o por `tag`
- lectura histórica **solo cuando el endpoint OPC UA expone `read_raw_history`**
- dry-run
- perfiles (`profiles`)
- catálogo opcional CSV/JSON para resolver tag -> node id
- discovery por browse del árbol OPC UA
- errores estructurados y resultados parciales

## Qué queda explícitamente fuera
- cliente nativo **OPC DA/DCOM**
- acceso directo a **Continuous Historian**, **Event Chronicle**, **Batch Historian** o SQL/ODBC propietarios
- APIs internas propietarias de configuración/ingeniería DeltaV
- writes/commands/downloads/acknowledgements
- garantías de cobertura para cualquier versión/licencia/gateway sin sistema real

## Decisión de runtime
Se eligió **Python + asyncua** porque:
- el repo es Python-first
- `asyncua` ya encaja con el stack OT existente
- permite implementar localmente connect/test/read/discover de forma portable
- evita depender de COM/DCOM/SDKs Windows-only imposibles de validar bien aquí

## Configuración mínima
```json
{
  "host": "deltav-gateway.local"
}
```

## Configuración recomendada
```json
{
  "endpoint": "opc.tcp://deltav-gateway.local:4840",
  "username": "operator",
  "password": "env:DELTAV_PASSWORD",
  "security_mode": "none",
  "security_policy": "None",
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25,
  "history_max_values": 500,
  "tag_catalog_path": "/data/deltav-tags.csv"
}
```

## Seguridad OPC UA
Si el servidor exige seguridad OPC UA:

```json
{
  "endpoint": "opc.tcp://deltav-gateway.local:4840",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate": "/path/client-cert.der",
  "private_key": "/path/client-key.pem",
  "server_certificate": "/path/server-cert.der"
}
```

## Catálogo opcional
Se soportan CSV o JSON para ayudar a resolver tags. Campos útiles reconocidos:
- `tag`, `name`, `alias`, `parameter_path`
- `node_id`, `opc_item_path`, `opc_path`, `item_id`
- `description`, `area`, `module`, `parameter`, `unit`

Ejemplo CSV:
```csv
tag,node_id,description,area,module,parameter,unit
Area1/UnitA/PIC-101/PV,ns=2;s=Area1/UnitA/PIC-101/PV.CV,Pressure PV,Area1,PIC-101,PV.CV,bar
Area1/UnitA/FIC-102/OUT,ns=2;s=Area1/UnitA/FIC-102/OUT.CV,Flow output,Area1,FIC-102,OUT.CV,%
```

## Operaciones soportadas
### connect(config)
- normaliza `endpoint` desde `host` + `port`
- resuelve secretos vía `env:`
- soporta usuario/password
- valida límites
- soporta `dry_run`
- aplica retries del core

### test()
- verifica sesión activa
- intenta leer namespaces y el nodo `Objects`
- devuelve metadata útil de sesión

### read(query)
Soporta dos operaciones:

#### Lectura actual
```json
{
  "operation": "current",
  "tags": ["Area1/UnitA/PIC-101/PV", "Area1/UnitA/FIC-102/OUT"]
}
```

También acepta `node_id` y `node_ids`.

#### Lectura histórica
Solo si el endpoint OPC UA realmente expone historia:
```json
{
  "operation": "history",
  "tag": "Area1/UnitA/PIC-101/PV",
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T01:00:00Z",
  "num_values": 100,
  "include_bounds": true
}
```

### discover()
- devuelve notas de alcance
- muestra preview del catálogo si existe
- navega el árbol OPC UA desde `Objects`
- limitado por `discover_max_depth` y `discover_max_nodes`

## Perfiles
`profiles` puede ser objeto o JSON string:
```json
{
  "profiles": {
    "main_pv": {
      "operation": "current",
      "domain": "production",
      "tags": ["Area1/UnitA/PIC-101/PV"]
    }
  }
}
```

Luego:
```json
{
  "profile": "main_pv"
}
```

## Qué valida bien a nivel local
- construcción de endpoint/config
- auth y parámetros de seguridad
- carga de catálogos CSV/JSON
- resolución tag->node_id
- lecturas current/history contra clientes mockeados
- discover y browse preview
- resultados parciales / errores estructurados
- cumplimiento del schema común del repo

## Qué requiere entorno real sí o sí
- endpoint/gateway DeltaV real
- credenciales reales
- namespaces, tags y node ids reales
- certificados/políticas de seguridad reales
- confirmar si el servidor expone historia OPC UA o solo valores actuales
- validar diferencias por versión/licencia/gateway del deployment

## Cobertura exacta soportada
**Soportado:**
- DeltaV leído vía **OPC UA**
- directo o mediante gateway/túnel a OPC UA
- current reads siempre
- history reads solo cuando el endpoint OPC UA lo publica

**No soportado en esta versión:**
- DeltaV OPC DA/DCOM nativo
- queries SQL/ODBC directas al historian
- cobertura específica de Event Chronicle / Batch Historian / APIs propietarias

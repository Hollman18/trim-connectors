# abb_800xa

- Category: scada
- Runtime: python
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Covered transport: OPC UA northbound telemetry
- Supplemental metadata path: CSV/JSON tag catalog export

## Resumen ejecutivo
El conector `abb_800xa` quedó implementado de forma **seria, usable y honesta** para **ABB Ability System 800xA expuesto hacia Trim por un endpoint OPC UA estándar**. Además, se añadió soporte a **catálogos CSV/JSON** para resolver `tag` y `aspect_path` hacia `node_id`, y se soportó **lectura histórica** sólo cuando el endpoint OPC UA real la expone.

## Qué investigué y cómo decidí
Al aterrizar System 800xA, las rutas plausibles de integración eran estas:

1. **OPC DA / DCOM clásico**
   - Históricamente realista en entornos ABB/SCADA.
   - Problema: Windows/COM/DCOM, baja portabilidad y validación local muy pobre en este repo Linux/Python.
   - Decisión: **descartada** como path principal.

2. **APIs propietarias / Workplace / engineering / Aspect internals**
   - Pueden existir para tooling, automatización o funciones concretas.
   - Problema: muy dependientes de versión, licencias, despliegue y stack ABB específico; mala mantenibilidad aquí.
   - Decisión: **fuera de alcance** para este conector.

3. **Historian / Information Management / SQL u ODBC**
   - Realista para algunos despliegues y reporting.
   - Problema: no es un contrato universal para “leer 800xA”; depende de qué módulo/licencia/base real esté instalado y cómo se modele la historia.
   - Decisión: **no elegido como data path principal**.

4. **OPC UA expuesto northbound por 800xA o por su capa de conectividad/gateway**
   - Es la vía más estándar, portable y defendible para este repo.
   - Permite `connect`, `test`, `read` y `discover` de forma verificable localmente.
   - Permite además leer historia **si y solo si** el endpoint OPC UA concreto la expone.
   - Decisión: **vía elegida**.

## Decisión técnica final
### Runtime elegido
**Python + asyncua**

### Por qué
- el repositorio es Python-first
- ya existe patrón sólido en conectores OPC UA/SCADA del repo
- permite sesiones portables y testeables localmente
- evita prometer integración basada en componentes Windows-only
- deja la deuda final bien aislada al entorno ABB real

## Cobertura exacta que SÍ tiene
Este conector cubre:
- **ABB Ability System 800xA leído por OPC UA**
- autenticación básica por usuario/password cuando el endpoint la soporta
- seguridad OPC UA básica (`security_mode`, `security_policy`, `certificate`, `private_key`, `server_certificate_path`)
- `discover` por browse OPC UA
- `read` por `node_id`, `node_ids`, `tag`, `tags`, `aspect_path`, `aspect_paths`
- resolución de nombres ABB vía catálogo CSV/JSON
- `dry_run` útil para validación local
- perfiles de consulta (`profiles`)
- lecturas **históricas** cuando el servidor OPC UA expone `read_raw_history`
- manejo de resultados parciales y errores estructurados

## Cobertura exacta que NO tiene
Este conector **no** cubre:
- cliente nativo **OPC DA/DCOM**
- APIs internas de ingeniería / Workplace / Aspect Server
- acceso directo a esquemas SQL de Information Management/historian como contrato principal
- escrituras, comandos, acknowledges, ingeniería o batch ops
- garantía de compatibilidad con todas las ediciones/licencias/versiones 800xA

## Parte/familia de 800xA que queda cubierta
Cobertura explícita actual:
- **System 800xA con exposición northbound OPC UA**
- **capa de conectividad/gateway ABB asociada a 800xA**
- **datos AC 800M** sólo en la medida en que ya estén visibles en ese endpoint OPC UA
- **histórico** sólo cuando el endpoint OPC UA concreto publique acceso histórico utilizable

No se afirma cobertura universal de todos los módulos 800xA ni de todos los caminos de integración ABB.

## Configuración
### Mínima
```json
{
  "host": "800xa-gateway.local"
}
```

### Típica
```json
{
  "endpoint": "opc.tcp://800xa-gateway.local:4840",
  "family": "system_800xa",
  "username": "operator",
  "password": "env:ABB_800XA_PASSWORD",
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25,
  "history_max_values": 500,
  "tag_catalog_path": "/data/abb-800xa-tags.csv"
}
```

### Con seguridad OPC UA
```json
{
  "endpoint": "opc.tcp://800xa-gateway.local:4840",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/client-cert.der",
  "private_key_path": "/path/client-key.pem",
  "server_certificate_path": "/path/server.der"
}
```

### Ejemplo de catálogo CSV
```csv
tag,aspect_path,node_id,description,site,area,controller,aspect,engineering_unit,history_enabled
PlantA.Area1.Unit10.Motor101.Speed,PlantA.Area1.Unit10.Motor101.Speed,ns=3;s=PlantA.Area1.Unit10.Motor101.Speed,Motor speed,PlantA,Area1,AC800M-01,ProcessValue,rpm,true
PlantA.Area1.Unit10.Motor101.Run,PlantA.Area1.Unit10.Motor101.Run,ns=3;s=PlantA.Area1.Unit10.Motor101.Run,Motor running,PlantA,Area1,AC800M-01,Status,,false
```

### Ejemplo de `read()` actual
```json
{
  "aspect_paths": [
    "PlantA.Area1.Unit10.Motor101.Speed",
    "PlantA.Area1.Unit10.Motor101.Run"
  ]
}
```

### Ejemplo de `read()` histórico
```json
{
  "operation": "history",
  "aspect_path": "PlantA.Area1.Unit10.Motor101.Speed",
  "start_time": "2026-04-19T00:00:00Z",
  "end_time": "2026-04-19T01:00:00Z",
  "num_values": 100,
  "include_bounds": true
}
```

## Errores y comportamiento operativo
- si no hay conexión activa: `not_connected`
- si la configuración es inválida: error de configuración
- si algunos nodos fallan y otros no: `status = partial` con `partial_read`
- si la seguridad OPC UA está habilitada sin material de certificado/clave: error de configuración
- si el catálogo no existe o tiene formato inválido: error de configuración
- si se pide historia pero el cliente/nodo no la expone: error honesto, no falso positivo

## Qué queda pendiente SOLO por entorno real
Lo único pendiente al final es validar contra un entorno real ABB 800xA:
- endpoint OPC UA real
- gateway/servidor/capa de conectividad real
- credenciales reales
- certificados reales, si aplica
- tags, `node_id`, `aspect_path`, namespaces y browse model reales
- confirmación de licencias/versiones/módulos exactos desplegados
- confirmar si el histórico deseado está realmente expuesto por OPC UA en ese entorno

## Estado final de madurez real
**implemented-locally-hardened**

Interpretación honesta:
- sí: está implementado localmente con `connect/test/read/discover`, config robusta, retries, catálogo, docs y tests
- sí: la deuda remanente quedó concentrada en el entorno ABB real
- no: todavía no está validado contra una instalación 800xA real con licencias/endpoints reales

## Archivos clave
- código: `connectors/scada/abb_800xa/connector.py`
- config: `connectors/scada/abb_800xa/config.json`
- manifest: `manifests/abb_800xa.json`
- tests: `tests/unit/test_abb_800xa_connector.py`

# siemens_wincc

- Category: scada
- Runtime: python
- Status: implemented-v2
- Auth: credentials
- Recommended library: asyncua
- Covered transport: OPC UA

## Resumen ejecutivo
El conector `siemens_wincc` quedó implementado **como integración WinCC vía OPC UA**. Esta decisión es deliberada: Siemens WinCC no es una sola plataforma homogénea con una API universal y portable. Existen varias familias/ediciones con distintos mecanismos de integración:

- **WinCC Unified**: scripting/objeto runtime, ingeniería TIA, capacidades web/HMI y opciones de interoperabilidad según edición/licencia
- **WinCC Professional / Runtime Advanced**: integración clásica en ecosistema SIMATIC/TIA, a menudo complementada con OPC/bridges
- **WinCC OA**: producto aparte, con APIs y modelo técnico diferentes
- **archives / historian / export / SQL**: dependen mucho de edición, licenciamiento, topología y configuración del proyecto

Por eso, en vez de prometer una falsa “compatibilidad total WinCC”, el conector cubre de forma honesta la vía más estándar, interoperable y localmente verificable: **lectura y descubrimiento sobre un endpoint OPC UA expuesto por WinCC o por su capa de integración asociada**.

## Investigación realizada
Se evaluaron estas vías reales de integración:

1. **OPC UA**
   - Ventajas: estándar industrial, acceso remoto, browse/read claros, portable, compatible con el stack Python del repo.
   - Inconvenientes: depende de que la edición/licencia/proyecto WinCC exponga OPC UA y de conocer el namespace real.
   - Resultado: **vía elegida**.

2. **OPC DA / COM**
   - Ventajas: históricamente frecuente en ecosistemas SCADA Windows.
   - Inconvenientes: Windows-only, COM/DCOM, complejidad alta, peor portabilidad y peor encaje en este repo Linux/Python.
   - Resultado: descartado para esta implementación local.

3. **APIs propietarias / SDK del vendor / .NET**
   - Ventajas: acceso más profundo cuando existe SDK oficial para una variante específica.
   - Inconvenientes: cobertura desigual entre variantes WinCC, dependencia de Windows/SDK/licencias, difícil validación local aquí.
   - Resultado: no elegido como runtime principal.

4. **Historian / archives / SQL / export files**
   - Ventajas: útil para datos históricos.
   - Inconvenientes: muy dependiente de edición concreta, esquema real, instalación, versión y permisos; no existe una ruta única y fiable para “WinCC” en general.
   - Resultado: fuera de alcance de esta versión.

5. **WinCC OA APIs**
   - Ventajas: muy potentes para WinCC OA.
   - Inconvenientes: WinCC OA no es equivalente a WinCC Unified/Professional; requeriría un conector distinto o cobertura separada.
   - Resultado: explícitamente fuera de este conector.

## Decisión técnica final
### Runtime elegido
**Python + asyncua**

### Motivos
- el repositorio es Python-first
- ya existe precedente OT con `opcua`
- `asyncua` permite connect/test/read/discover con buena ergonomía
- evita acoplar el conector a Windows/.NET sin posibilidad de validarlo aquí
- es la ruta con mayor valor práctico local y mejor mantenibilidad

## Variante WinCC que SÍ cubre
Este conector cubre:

- **Siemens WinCC accesible por OPC UA**
- especialmente escenarios donde un **WinCC Unified / PC Runtime** o **WinCC Professional / Runtime Advanced** expone datos de tags por OPC UA
- también escenarios en los que la exposición OPC UA proviene de una capa Siemens relacionada y el consumidor ve un endpoint OPC UA estándar

## Variante WinCC que NO cubre
Este conector no cubre:

- **WinCC OA** por APIs nativas
- acceso directo a **historian/archive** propietario de WinCC
- APIs internas de scripting JavaScript/VBS
- escritura de consignas/comandos
- alarmas, recetas, usuarios, pantallas o ingeniería del proyecto
- validación de matrices exactas de compatibilidad por edición/licencia/versionado Siemens

## Capacidades implementadas
### connect
- acepta `endpoint` o `host` + `port`
- construye `opc.tcp://host:port` si no se pasa endpoint
- soporta `username` / `password`
- soporta resolución de secretos vía `env:`
- soporta modo `dry_run`
- soporta seguridad OPC UA básica (`security_mode`, `security_policy`, `certificate`, `private_key`)
- usa retries del core
- guarda metadata de sesión

### test
- valida que existe sesión
- intenta leer namespaces cuando el cliente lo soporta
- inspecciona el nodo `Objects`
- devuelve metadata diagnóstica útil

### read
- soporta `node_id` o `node_ids`
- aplica límite `read_max_nodes`
- serializa valores/timestamps a JSON de forma segura
- devuelve `partial` si fallan algunos nodos
- nunca expone tracebacks crudos en la respuesta de negocio

### discover
- navega el árbol OPC UA desde `Objects`
- limita profundidad (`discover_max_depth`)
- limita cardinalidad (`discover_max_nodes`)
- devuelve `node_id`, browse name, display name, path, node class y número de hijos

## Configuración
### Mínima
```json
{
  "host": "wincc.local"
}
```

### Típica
```json
{
  "endpoint": "opc.tcp://wincc.local:4840",
  "username": "operator",
  "password": "env:WINCC_PASSWORD",
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25
}
```

### Con seguridad OPC UA
```json
{
  "endpoint": "opc.tcp://wincc.local:4840",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate": "/path/client-cert.der",
  "private_key": "/path/client-key.pem"
}
```

## Contrato operativo
### `read()` ejemplo
```json
{
  "node_ids": [
    "ns=3;s=Motor1.Speed",
    "ns=3;s=Motor1.State"
  ]
}
```

### Respuesta esperada
- `status = ok` si todos los nodos se leen
- `status = partial` si algunos fallan
- `status = error` si falla toda la operación o no hay conexión

## Riesgos y límites conocidos
- la exposición OPC UA puede no estar habilitada en todas las ediciones/proyectos WinCC
- el namespace real depende del proyecto
- seguridad/certificados OPC UA puede requerir tuning por entorno
- sin sistema real no se puede certificar la matriz exacta de compatibilidad Siemens
- historian real y modelos avanzados siguen pendientes por entorno y variante

## Qué falta SOLO por entorno real
- endpoint WinCC real
- credenciales reales
- certificados reales, si aplica
- `node_id`/tags reales
- verificar edición y versión exactas de WinCC
- validar comportamiento contra historian/archives reales si el cliente lo pide, probablemente con conector aparte o extensión dedicada

## Estado real de madurez
**implemented-v2**

Interpretación honesta:
- sí: implementado de forma local, usable, probado con tests unitarios y dry-run
- no: todavía no está lab-tested ni field-tested contra WinCC real

## Archivos relacionados
- código: `connectors/scada/siemens_wincc/connector.py`
- config: `connectors/scada/siemens_wincc/config.json`
- manifest: `manifests/siemens_wincc.json`
- tests: `tests/unit/test_siemens_wincc_connector.py`

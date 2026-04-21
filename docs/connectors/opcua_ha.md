# opcua_ha

- Category: ot
- Runtime: python
- Status: implemented-locally-hardened
- Auth: credentials
- Recommended library: asyncua
- Compatibility status: local validated, remote OPC UA HA validation pending

## Resumen ejecutivo
`opcua_ha` es la variante de **alta disponibilidad honesta** para OPC UA dentro del repo.

La decisión técnica es deliberadamente conservadora: **HA aquí significa failover cliente entre múltiples endpoints OPC UA configurados con prioridad/orden**. No finge clustering mágico, no promete active-active, no afirma replicación de estado entre servidores ni coherencia entre namespaces de distintos nodos si el entorno real no la garantiza.

## Qué investigué y cómo refiné la vía de HA
En OPC UA, una aproximación realista y mantenible para este repo no es inventar un "cluster OPC UA" a nivel conector. Lo razonable localmente era evaluar estas opciones:

1. **Cliente único con failover ordenado entre endpoints**
   - varios `opc.tcp://...` candidatos
   - prioridad explícita
   - intenta el siguiente endpoint si el activo falla
   - misma interfaz de lectura/discovery
   - deuda real queda donde debe quedar: servidores, certificados, políticas y comportamiento de failover real

2. **Multi-sesión simultánea / active-active desde el cliente**
   - mucho más compleja
   - abre preguntas de coherencia, duplicidad, quorum, divergencia de namespace y semántica de timestamps
   - no era razonable para este catálogo sin validación fuerte de campo

3. **Prometer HA basada en redundancia del servidor OPC UA**
   - posible en algunos vendors/productos
   - pero eso ya depende del entorno real, no del conector genérico
   - sería deshonesto presentarlo como capacidad general del repo

### Decisión final de HA
Se implementó **client-side failover por prioridad/orden**, con una sola sesión activa cada vez.

Eso significa:
- si el primer endpoint no conecta, se intenta el siguiente
- si una operación falla por error transitorio, el conector puede mover la sesión al siguiente candidato y reintentar la operación
- el resultado expone metadata de HA y endpoint activo

Eso NO significa:
- active-active
- balanceo de carga
- replicación de sesiones
- sincronización de datos entre servidores
- restauración automática al primario con comprobación continua
- garantía de que el endpoint de respaldo tenga el mismo namespace, nodos, certificados o políticas que el primario

## Runtime elegido y por qué
**Python + asyncua**

Se mantuvo el mismo runtime/librería que `opcua` porque:
- es el camino ya coherente con el repo
- permite reutilizar la implementación madura del conector base OPC UA
- reduce deuda operativa y de mantenimiento
- permite pruebas locales útiles con clientes fake
- deja la deuda remota exactamente donde debe quedar: en planta/lab real

## Implementación realizada
`opcua_ha` reutiliza la base de `opcua` y añade capa HA específica.

### Connect
- acepta:
  - `endpoints` como lista de strings u objetos
  - o `primary_endpoint` + `secondary_endpoints`
  - o fallback simple desde `host`/`endpoint` individual
- ordena candidatos por `priority` y luego por orden de declaración
- intenta conectar secuencialmente hasta encontrar un endpoint utilizable
- conserva metadata del endpoint activo
- soporta `dry_run`

### Test
- ejecuta `test()` del conector OPC UA base sobre el endpoint activo
- si el endpoint activo cae con error transitorio, intenta failover al siguiente candidato y repite
- añade metadata HA al payload

### Read
- soporta todo lo ya soportado por `opcua`:
  - `node_id`
  - `node_ids`
  - `tag`
  - `tags`
  - `profile`
- si la lectura encuentra fallo transitorio, intenta failover al siguiente endpoint y reintenta una vez la operación
- conserva partials del base connector cuando aplica
- añade metadata HA al payload

### Discover
- reutiliza browse/discovery del conector base
- si el endpoint activo falla de forma transitoria, intenta el siguiente
- añade metadata HA a los items de discovery

### Config robusta
Campos HA principales:
- `endpoints`
- `primary_endpoint`
- `secondary_endpoints`
- `failover_mode` (`priority` u `ordered`)
- `retry_read_with_failover`
- `prefer_primary_on_reconnect` (documentado pero sin prometer reprobe continuo)

Más todos los campos heredados de `opcua`:
- auth
- seguridad
- retries
- browse/read limits
- profiles
- logging sanitizado

## Ejemplos de configuración
### HA mínima
```json
{
  "endpoints": [
    {"name": "primary", "endpoint": "opc.tcp://10.0.0.10:4840", "priority": 1},
    {"name": "secondary", "endpoint": "opc.tcp://10.0.0.11:4840", "priority": 2}
  ],
  "username": "opcuser",
  "password": "env:OPCUA_PASSWORD"
}
```

### HA con objetos endpoint
```json
{
  "endpoints": [
    {
      "name": "line-a-primary",
      "host": "10.10.1.20",
      "port": 4840,
      "priority": 1
    },
    {
      "name": "line-a-secondary",
      "host": "10.10.1.21",
      "port": 4840,
      "priority": 2
    }
  ],
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der"
}
```

### Lectura
```json
{
  "node_ids": [
    "ns=2;s=Line1.Temperature",
    "ns=2;s=Line1.State"
  ],
  "domain": "production"
}
```

## Qué significa HA aquí
**Sí significa:**
- lista ordenada de endpoints
- elección del primero disponible
- failover al siguiente candidato ante fallo transitorio del activo
- una sola sesión activa a la vez
- metadata explícita sobre endpoint activo y conteo de failovers

**No significa:**
- clúster OPC UA universal
- HA de servidor resuelta solo por el cliente
- consenso o replicación entre servidores
- idénticos node ids garantizados en todos los endpoints
- cero pérdida de sesión/lectura al cambiar de endpoint
- recuperación automática al primario con health-check permanente

## Pruebas locales relevantes
Se añadieron tests unitarios para cubrir:
- orden de prioridad en conexión
- fallback al segundo endpoint si el primero falla al conectar
- failover en lectura tras error transitorio
- metadata HA en `test()` y `discover()`
- rechazo de configuración inválida de endpoints

## Qué queda pendiente SOLO por entorno real
Solo lo que realmente depende del entorno remoto:
- endpoints reales y su reachability
- certificados reales, trust stores y policies reales
- verificar que los endpoints representan de verdad un par redundante útil
- comprobar compatibilidad real de namespaces/node ids entre primario y respaldo
- observar comportamiento real de failover, tiempos de reconexión y calidad de datos

## Estado final de madurez real
**implemented-locally-hardened**

Interpretación honesta:
- localmente quedó fuerte y usable
- el enfoque HA elegido es realista para un conector genérico
- la deuda remanente está concentrada en la validación real del entorno OPC UA redundante
- no debe venderse como `lab-tested`, `field-tested` ni `production-ready` hasta medirlo contra servidores reales

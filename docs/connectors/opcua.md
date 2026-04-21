# opcua

- Category: ot
- Runtime: python
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: asyncua
- Compatibility status: local validated, remote OPC UA validation pending

## Resumen ejecutivo
`opcua` quedó convertido en el **conector base transversal OPC UA** del repo: una pieza genérica, endurecida y reutilizable para cualquier servidor/gateway/capa OT que exponga datos por **OPC UA estándar**.

No intenta fingir conocimiento de un producto específico. Su valor es precisamente el contrario: ofrecer una base sólida para conectar con PLC runtimes, gateways, SCADA, historians y middleware industrial cuando la interfaz northbound real es OPC UA.

## Qué investigué y cómo decidí
Las rutas realistas para un conector OPC UA genérico en este repo eran básicamente estas:

1. **Python + asyncua**
   - encaja con el runtime dominante del repo
   - ya existe como dependencia OT y patrón local en otros conectores
   - cubre conexión, lectura, browse y configuración de seguridad razonable
   - permite pruebas locales con clientes fake sin depender de planta real

2. **FreeOpcUa / python-opcua legacy path**
   - conceptualmente parecido, pero menos alineado con el patrón ya usado aquí
   - aportaba menos valor que consolidar el estándar local existente

3. **.NET / C# OPC UA stack**
   - técnicamente potente
   - pero rompe la coherencia del repo y aumenta bastante el coste operativo local
   - no era la mejor elección para cerrar la deuda local ya existente

4. **Go / Java / nativo**
   - válidos en abstracto
   - pero sobredimensionados para el objetivo inmediato de este catálogo y este runtime

### Decisión final
**Python + asyncua**

Porque es la opción más razonable para este repo hoy:
- maximiza reutilización de patrones ya validados
- mantiene homogeneidad operativa
- permite cubrir `connect`, `test`, `read` y `discover` con buena ergonomía
- deja la deuda final concentrada solo en entorno real, que es exactamente el criterio pedido

## Implementación realizada
### `connect`
- acepta `endpoint` o construye `opc.tcp://host:port/path`
- soporta sesión anónima o username/password
- soporta tuning de timeout y retry policy
- soporta `security_mode` + `security_policy`
- exige `certificate_path` y `private_key_path` cuando se habilita seguridad OPC UA
- aplica redacción de secretos en logs
- guarda configuración para reconexión posterior
- soporta `dry_run`

### `test`
- devuelve resultado estructurado de conectividad
- expone conteo/previews de endpoints cuando el cliente lo soporta
- expone namespaces cuando el cliente lo soporta
- informa hijos bajo `Objects` como señal de browse mínimo

### `read`
- soporta:
  - `node_id`
  - `node_ids`
  - `tag`
  - `tags`
  - `profile`
- soporta arrays JSON string o listas reales
- limita cardinalidad con `read_max_nodes`
- devuelve `partial` cuando algunos nodos fallan y otros no
- intenta reconectar si detecta fallo transitorio de lectura
- normaliza valores, bytes, timestamps y nombres

### `discover`
- devuelve notas explícitas sobre alcance
- hace browse desde uno o más roots configurables
- limita profundidad, hijos por nivel y total de nodos
- devuelve `node_id`, `browse_name`, `display_name`, `node_class`, `depth` y `parent_node_id`
- incluye preview útil en `dry_run`

### Config robusta
Campos principales:
- `host`, `port`, `path`, `endpoint`
- `username`, `password`
- `timeout_seconds`, `session_timeout_seconds`
- `retry_total_time_budget_seconds`, `retry_base_delay_seconds`, `retry_backoff_multiplier`, `retry_max_delay_seconds`, `max_retries`
- `security_mode`, `security_policy`
- `certificate_path`, `private_key_path`, `server_certificate_path`
- `browse_root_node_ids`, `browse_max_depth`, `browse_max_children`, `discover_max_nodes`
- `read_max_nodes`
- `profiles`
- `vendor`, `asset`, `application_uri`, `application_name`

## Qué NO cubre deliberadamente
- OPC DA/DCOM
- writes / commands / subscriptions
- semántica propietaria de cada vendor
- alarmas/historian específicos fuera del browse/read OPC UA base

Eso no es una carencia accidental: es una delimitación intencional para que el conector siga siendo genérico, honesto y mantenible.

## Configuración
### Mínima
```json
{
  "host": "192.168.1.20",
  "port": 4840,
  "username": "opcuser",
  "password": "env:OPCUA_PASSWORD"
}
```

### Anónima
```json
{
  "host": "192.168.1.20",
  "port": 4840
}
```

### Segura
```json
{
  "endpoint": "opc.tcp://192.168.1.20:4840",
  "username": "opcuser",
  "password": "env:OPCUA_PASSWORD",
  "security_mode": "SignAndEncrypt",
  "security_policy": "Basic256Sha256",
  "certificate_path": "/path/to/client-cert.der",
  "private_key_path": "/path/to/client-key.pem",
  "server_certificate_path": "/path/to/server-cert.der"
}
```

### Perfil ejemplo
```json
{
  "profiles": {
    "line_1": {
      "domain": "production",
      "node_ids": [
        "ns=2;s=Line1.Temperature",
        "ns=2;s=Line1.State"
      ]
    }
  }
}
```

## Ejemplos de consulta
### Lectura simple
```json
{
  "node_id": "ns=2;s=Line1.Temperature"
}
```

### Lectura múltiple
```json
{
  "node_ids": [
    "ns=2;s=Line1.Temperature",
    "ns=2;s=Line1.State"
  ],
  "domain": "production"
}
```

### Lectura por perfil
```json
{
  "profile": "line_1"
}
```

## Pruebas locales relevantes
Se añadieron tests unitarios que cubren:
- construcción de endpoint en dry-run
- auth y seguridad en conexión live simulada
- validación de requisitos de seguridad
- read dry-run simple y múltiple
- partial read cuando falla parte de los nodos
- profiles
- reconnect tras fallo transitorio
- `test()` estructurado
- `discover()` en dry-run y browse live simulado
- error limpio para perfiles inexistentes

## Qué queda pendiente SOLO por entorno real
Únicamente:
- servidor OPC UA real accesible
- credenciales reales
- certificados reales y trust chain real
- namespaces reales
- node ids reales
- confirmar políticas/endpoint/security habilitados en el servidor real

## Estado final de madurez real
**implemented-v2-hardened**

Interpretación honesta:
- sí: quedó muy por encima de un scaffold y es utilizable localmente
- sí: tiene cobertura seria de connect/test/read/discover, guardrails, retry, reconexión, docs y tests
- sí: la deuda remanente está bien aislada al entorno real OPC UA
- no: todavía no es `field-tested` ni `production-ready` porque falta validación contra un servidor real

## Archivos clave
- código: `connectors/ot/opcua/connector.py`
- config: `connectors/ot/opcua/config.json`
- manifest: `manifests/opcua.json`
- tests: `tests/unit/test_opcua_connector.py`

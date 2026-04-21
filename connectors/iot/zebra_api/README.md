# zebra_api

- Runtime: Python
- Transport: raw TCP
- Status: implemented-locally-hardened

## Qué integra realmente
`zebra_api` modela la superficie **más realista y repetible localmente** para muchos dispositivos Zebra de impresión industrial / desktop / mobile con **Link-OS**: el canal **SGD (Set/Get/Do)** expuesto por red, normalmente en **TCP/9100**.

No inventa un REST universal de Zebra porque ese contrato no existe de forma homogénea entre familias, generaciones y despliegues. Tampoco intenta fingir cobertura de Zebra entera (escáneres, Android EMM, RFID, cloud control plane, etc.).

## Decisión técnica
### Vía investigada
Se evaluaron tres caminos razonables:
1. **HTTP/REST/browser endpoints del printer**
   - problema: no son uniformes entre modelos/firmwares
   - a menudo están pensados para UI, no para integración estable de backend
   - mucho riesgo de sobreprometer una API local inexistente o inconsistente

2. **Cloud/device-management APIs de Zebra**
   - problema: dependen de producto concreto, tenant, credenciales y endpoint real
   - no sirven como superficie local universal para un conector genérico `zebra_api`

3. **SGD sobre socket TCP del dispositivo**
   - sí es una superficie histórica y realista en Zebra Link-OS
   - sirve para identidad, red, estado y ciertas funciones diagnósticas
   - permite `connect`, `test`, `read` y `discover` honestos a nivel local

### Elección final
**Elegido: SGD sobre TCP** usando `! U1 getvar` y una subset segura de `! U1 do`.

## Runtime elegido y por qué
- **Runtime:** Python
- **Librería:** `socket` de la librería estándar

Razón:
- evita depender de un SDK de Python no estándar o no mantenido para Zebra
- la operación real requerida es simple: abrir socket, enviar comando SGD, leer respuesta
- encaja bien con el core ya existente del repo (payloads, retries, tests unitarios)
- maximiza portabilidad local y minimiza deuda artificial

## Alcance soportado
### connect
- valida config
- resuelve `endpoint` o `host`/`port`
- aplica política de timeout/retries
- ejecuta preflight real consultando una lista de variables (`preflight_vars`) hasta que alguna responda

### test
- en `dry_run`: valida configuración y devuelve preview
- en vivo: confirma reachability y respuesta SGD real

### read
Operaciones soportadas:
- `getvar`
- `getvars`
- `do` (subset segura por whitelist)
- `raw_command`

#### `getvar`
```json
{
  "operation": "getvar",
  "setting": "device.unique_id"
}
```

#### `getvars`
```json
{
  "operation": "getvars",
  "settings": [
    "device.unique_id",
    "apl.name",
    "ip.addr"
  ]
}
```

#### `do` seguro
Por defecto solo se habilita:
- `file.dir`

```json
{
  "operation": "do",
  "setting": "file.dir",
  "value": "E:"
}
```

#### `raw_command`
```json
{
  "operation": "raw_command",
  "command": "! U1 getvar \"apl.name\""
}
```

`raw_command` puede deshabilitarse con `allow_raw_command=false`.

## Discover
`discover()` devuelve:
- notas de alcance
- inventario de identidad (`device.unique_id`, `apl.name`, etc.)
- inventario de red (`ip.addr`, `ip.netmask`, etc.)
- inventario de estado (`power.source`, `print.tone`, etc.)
- opcionalmente directorios (`file.dir`) para los volúmenes configurados

Importante: los nombres exactos de variables SGD pueden variar por modelo y firmware. Por eso el conector:
- permite personalizar listas de variables
- trata errores variable por variable en discover
- no asume que todas existen en toda la flota

## Config mínima
```json
{
  "connector_id": "zebra_api",
  "host": "192.168.1.50"
}
```

## Config recomendada
```json
{
  "connector_id": "zebra_api",
  "host": "192.168.1.50",
  "port": 9100,
  "timeout_seconds": 10,
  "connect_timeout_seconds": 5,
  "read_timeout_seconds": 5,
  "response_idle_timeout_seconds": 0.25,
  "max_retries": 2,
  "retry_total_time_budget_seconds": 10,
  "preflight_vars": [
    "device.unique_id",
    "apl.name",
    "ip.addr"
  ],
  "discover_identity_vars": [
    "device.unique_id",
    "apl.name",
    "device.friendly_name"
  ],
  "discover_network_vars": [
    "ip.addr",
    "ip.netmask",
    "ip.gateway"
  ],
  "discover_status_vars": [
    "power.source",
    "print.tone",
    "media.type"
  ],
  "discover_include_file_dir": true,
  "discover_file_dir_args": [
    "E:",
    "R:"
  ],
  "safe_do_commands": [
    "file.dir"
  ],
  "allow_raw_command": true,
  "allow_dangerous_do": false,
  "strip_wrapping_quotes": true,
  "command_prefix": "! U1",
  "command_terminator": "\\r\\n"
}
```

## Seguridad y guardrails
- `setvar` no está expuesto como operación de alto nivel
- `do` está limitado por whitelist salvo que se active explícitamente `allow_dangerous_do=true`
- `raw_command` puede desactivarse
- se mapean errores de socket/timeout/respuesta vacía/rechazo del printer
- retries con backoff para fallos transitorios

## Qué cubre bien
- reachability del canal Zebra/SGD
- lectura de variables SGD
- lectura batcheada lógica (`getvars` secuencial con partials)
- inventario base del dispositivo
- discover configurable por listas de variables
- listado de ficheros por `file.dir`
- pruebas locales serias con sockets falsos

## Qué NO cubre
De forma explícita, este conector **no** cubre:
- Zebra scanners / DataWedge / Android EMDK
- Zebra RFID APIs
- Printer Profile Manager Enterprise / cloud APIs
- web UI scraping del printer
- ZPL print job submission productiva
- configuración write/change masiva segura
- todas las variables SGD existentes en todas las líneas Zebra

## Deuda legítima restante
Solo depende de entorno real:
- un dispositivo Zebra real o emulador suficientemente fiel
- firmware/modelo real con soporte SGD
- validación de variables SGD exactas soportadas por esa flota
- respuesta real de `file.dir` y nombres de unidades (`E:`, `R:`, etc.)
- red real, ACLs y reachability reales

## Madurez honesta
**implemented-locally-hardened**

Eso significa:
- implementación local sólida
- conectividad, lectura, discover, retries, errores y docs resueltos
- tests unitarios útiles presentes
- todavía no `lab-tested` ni `field-tested` porque falta impresora Zebra real

# CAN bus / CANopen

## Qué investigué
Investigué la vía más realista y mantenible para este repo sin inventar una pila propietaria:

1. **`python-can` como base de acceso al bus CAN**
   - expone una API unificada `Bus()` para múltiples backends
   - en Linux, la vía más natural y estable es **SocketCAN**
   - para pruebas locales sin hardware, el backend **`virtual`** de `python-can` permite intercambio de frames dentro del mismo proceso
   - `python-can` también documenta backends como `slcan`, `pcan`, `kvaser`, `ixxat`, `vector` y `socketcand`

2. **SocketCAN como camino preferido en Linux**
   - la documentación de `python-can` para SocketCAN lo posiciona como integración nativa sobre la red de Linux
   - `vcan` permite pruebas sin hardware real
   - `can0`/`vcan0` son los nombres típicos de canal
   - el bitrate real normalmente se configura en la interfaz del sistema operativo, no se “adivina” desde la app

3. **`canopen` como capa opcional sobre `python-can`**
   - la librería `canopen` usa `python-can` por debajo
   - soporta `Network.connect(...)`, `scanner.search()` y nodos remotos con SDO
   - esto hace realista soportar **scan limitado de nodos CANopen** y **lectura SDO** de índices ya conocidos
   - no vuelve mágicamente autodescriptivo a todo el bus: para leer significado real siguen haciendo falta diccionario de objetos, nodos reales y mapa real del dispositivo

## Decisión técnica
### Runtime elegido
**Python**.

### Librerías elegidas
- **principal:** `python-can`
- **opcional para CANopen:** `canopen`

### Por qué
- el repo ya está claramente orientado a conectores Python
- `python-can` cubre el acceso al bus y múltiples interfaces sin meter código nativo ad hoc en este repo
- **SocketCAN** es el camino más razonable y Linux-first para despliegue realista en servidores/gateways Linux
- `python-can` **virtual** permite pruebas locales honestas sin hardware
- `canopen` añade una capa realista para scan/SDO sin mezclar semántica propietaria de dispositivos

## Qué implementa este conector
Este conector cubre dos superficies distintas pero relacionadas:

### 1) Raw CAN
- `connect()` a un bus CAN a través de `python-can`
- preferencia explícita por `socketcan`
- soporte local para `virtual`
- lectura de frames en `read(mode=raw)`
- filtros por `arbitration_id`, `arbitration_ids` o `can_filters`
- normalización de payloads:
  - `arbitration_id`
  - `arbitration_id_hex`
  - `is_extended_id`
  - `is_remote_frame`
  - `is_error_frame`
  - `dlc`
  - `data`
  - `data_hex`
  - `timestamp`
  - `channel`
- `decode_ascii` opcional para payloads simples

### 2) CANopen limitado pero realista
- `read(mode=canopen_sdo)` para leer **un** índice/subíndice conocido
- `read(mode=canopen_batch)` para leer **varios** SDO conocidos
- `discover()` puede intentar un **scan de node IDs CANopen** cuando el conector está conectado y `canopen_enabled=true`
- soporte opcional de `object_dictionary` para apuntar a un EDS/OD conocido
- decode básico de SDO para:
  - `hex`
  - `bytes`
  - `ascii`
  - `utf-8`
  - `bool`
  - `uint8/16/32/64`
  - `int8/16/32/64`

## Configuración
### Config mínima recomendada para Linux real
```json
{
  "interface": "socketcan",
  "channel": "can0",
  "bitrate": 500000,
  "timeout_seconds": 10
}
```

### Config local sin hardware
```json
{
  "interface": "virtual",
  "channel": "trim-can-test",
  "dry_run": true
}
```

### Config con CANopen habilitado
```json
{
  "interface": "socketcan",
  "channel": "can0",
  "bitrate": 250000,
  "canopen_enabled": true,
  "object_dictionary": "/path/device.eds"
}
```

### Campos relevantes
- `interface`: `socketcan`, `virtual`, `slcan`, `pcan`, `kvaser`, `ixxat`, `vector`, `socketcand`
- `channel`: nombre/canal del backend; p. ej. `can0`, `vcan0`, `PCAN_USBBUS1`, etc.
- `bitrate`: bitrate deseado/documentado; sigue dependiendo del backend y del entorno real
- `receive_own_messages`: útil en algunos escenarios de prueba
- `fd`: habilita intención CAN FD a nivel de bus cuando el backend lo soporta
- `canopen_enabled`: habilita operaciones CANopen
- `object_dictionary`: ruta a EDS/OD para lecturas CANopen conocidas
- `profiles`: plantillas de lectura repetible
- `interface_kwargs`: escape hatch para argumentos específicos de backend

## Ejemplos de lectura
### Leer frames raw
```json
{
  "mode": "raw",
  "max_messages": 10,
  "timeout_seconds": 1.0
}
```

### Leer solo un arbitration ID
```json
{
  "mode": "raw",
  "arbitration_id": "0x181",
  "max_messages": 5,
  "timeout_seconds": 1.0
}
```

### Leer varios arbitration IDs
```json
{
  "mode": "raw",
  "arbitration_ids": ["0x181", "0x182", "0x281"],
  "max_messages": 20
}
```

### Leer un SDO CANopen
```json
{
  "mode": "canopen_sdo",
  "node_id": 5,
  "index": "0x1000",
  "subindex": 0,
  "datatype": "hex"
}
```

### Leer varios SDO CANopen
```json
{
  "mode": "canopen_batch",
  "requests": [
    {
      "name": "device_type",
      "node_id": 5,
      "index": "0x1000",
      "subindex": 0,
      "datatype": "hex"
    },
    {
      "name": "vendor_id",
      "node_id": 5,
      "index": "0x1018",
      "subindex": 1,
      "datatype": "uint32"
    }
  ]
}
```

## Profiles
Se soportan perfiles para empaquetar lecturas repetibles.

Ejemplo:
```json
{
  "profiles": {
    "drive_a_identity": {
      "mode": "canopen_batch",
      "requests": [
        {"name": "device_type", "node_id": 3, "index": "0x1000", "subindex": 0, "datatype": "hex"},
        {"name": "vendor_id", "node_id": 3, "index": "0x1018", "subindex": 1, "datatype": "uint32"}
      ]
    }
  }
}
```

Luego:
```json
{
  "profile": "drive_a_identity"
}
```

## test()
`test()` devuelve:
- en `dry_run`: confirmación de configuración, interfaz y canal
- en vivo: healthcheck del bus, metadata del backend y flags de CANopen/profiles

## discover()
`discover()` es **honesto** y no promete magia.

### Lo que sí devuelve
- alcance y limitaciones del conector
- interfaces soportadas por diseño del conector
- perfiles disponibles
- configuración activa
- metadata del bus si está conectado
- scan de node IDs CANopen si está habilitado y el entorno lo permite

### Lo que NO promete
- descubrir el significado de CAN IDs arbitrarios
- inferir señales/DBC automáticamente
- descubrir bitrate real del bus con fiabilidad
- inventariar todos los dispositivos de un bus CAN genérico sin protocolo superior
- navegar PDOs y semántica de aplicación sin diccionario/mapa real

## Errores, retries y hardening
Implementado:
- validación fuerte de config
- retries/backoff para fallos transitorios
- reconnect único tras error transitorio en lectura
- logs estructurados
- `dry_run` consistente
- boundary adapter para aislar dependencias reales de `python-can` / `canopen`
- tests locales con clientes fake

## Qué cubre de CAN bus y qué no
### Sí cubre
- conexión local a un backend CAN realista vía `python-can`
- camino recomendado `socketcan`
- backend `virtual` para validación local
- lectura raw de frames CAN
- filtrado básico por ID/máscara
- scan de node IDs CANopen
- lectura SDO CANopen de índices ya conocidos

### No cubre
- decodificación semántica de señales basada en DBC
- J1939 completo
- NMEA 2000 completo
- DeviceNet completo
- PDO mapping automático y semántico de todos los nodos CANopen
- escritura/control de nodos
- gestión completa de NMT, heartbeat, EMCY, LSS o sincronización industrial
- autodetección robusta de bitrate
- validación de compatibilidad contra cada hardware/backend de `python-can`

## Dependencias reales que siguen siendo del entorno
Esto es deliberado y es la única deuda aceptable al final:
- interfaz CAN real (`can0`, adaptador USB-CAN, PCAN, Kvaser, etc.)
- bus real cableado y terminado correctamente
- tráfico real o nodos reales en el bus
- bitrate/config física real
- IDs reales / diccionario CANopen real / EDS real del dispositivo objetivo

## Estado de madurez real
**implemented-v2-hardened** a nivel local.

Eso significa:
- conector completo y usable localmente
- config robusta
- connect/test/read/discover implementados con alcance honesto
- retries/logging/errores estructurados
- tests unitarios útiles
- sin dependencia de hardware para validar la lógica del conector

Todavía **no** es `lab-tested` ni `field-tested` porque faltan únicamente las pruebas contra:
- interfaz CAN real
- bus real
- nodos/tramas reales
- bitrate/EDS reales

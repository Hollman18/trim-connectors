# SFTP

## Resumen
Conector para **SFTP sobre SSH** implementado en **Python** con **Paramiko**.

El alcance real del conector es:
- abrir sesión SSH/SFTP
- validar conectividad y auth
- inspeccionar rutas remotas
- listar directorios
- leer archivos de forma acotada
- descubrir árboles remotos con límites

No intenta cubrir operaciones mutativas del filesystem remoto.

## Qué se investigó
### 1) Vía de integración realista
Para SFTP había tres caminos razonables:
- **Paramiko** en Python
- binding nativo a **libssh/libssh2**
- wrappers basados en CLI (`sftp`, `ssh`, `scp`) o librerías menos estándar

### 2) Elección práctica para este repo
Se eligió **Paramiko** porque es la opción más coherente con el repositorio:
- el repo ya es Python-first
- evita meter runtime nativo adicional para un protocolo ya bien cubierto en Python
- resuelve de forma directa SSH auth, host keys, sesión y operaciones SFTP
- permite mocks/fakes locales sin requerir servidor real
- encaja bien con el core existente de retries, payload envelope y tests unitarios

### 3) Por qué no libssh/libssh2
Aunque puede ser válido para performance o despliegues muy específicos, aquí no es la mejor relación costo/beneficio porque:
- añade complejidad nativa innecesaria para el estado actual del repo
- complica portabilidad y setup local
- no aporta una ventaja decisiva para `connect/test/read/discover`

### 4) Por qué no wrappers sobre CLI
Usar `sftp`/`ssh` vía subprocess era menos deseable porque:
- parsing más frágil
- peor control del canal SFTP real
- manejo más pobre de host key policy y errores estructurados
- peor testabilidad local

## Runtime elegido y por qué
### Runtime
**Python**

### Librería
**Paramiko**

### Motivos
- integración natural con este repo
- soporte maduro de SSH/SFTP
- auth por password, clave privada y agent
- host key policy configurable
- `listdir_attr`, `stat/lstat`, `file(...).read()` y `normalize()` cubren exactamente lo que necesita el conector

## Qué implementa
## connect
- normalización robusta de config
- resolución de `env:VAR`
- `auth_mode`: `auto`, `password`, `private_key`, `agent`, `none`
- soporte para:
  - `password`
  - `private_key_path`
  - `private_key` inline
  - `passphrase`
- políticas de host key:
  - `reject`
  - `auto_add`
  - `warning`
- carga opcional de system host keys y `known_hosts_path`
- configuración de timeouts separados (`connect`, `banner`, `auth`, `channel`)
- retries/backoff sobre fallos transitorios
- logging estructurado con redacción de secretos

## test
- en `dry_run` valida config sin red
- en vivo hace `stat()` sobre `test_path`/`root_path`
- devuelve metadata útil del path y cwd remoto cuando el servidor lo permite

## read
Soporta `operation`:
- `file`
- `text`
- `binary`
- `directory`
- `stat`

### Lectura de archivo
- offset configurable
- `max_bytes` configurable
- modo texto con `encoding` y `errors`
- modo binario devolviendo `content_base64`
- metadata de truncamiento, bytes leídos y atributos del archivo
- si el archivo queda truncado por `max_bytes`, el envelope devuelve `status=partial` con `error.code=read_truncated` en vez de fingir lectura completa

### Directorios
- `listdir_attr()`
- records normalizados con tipo, tamaño, uid/gid, mode y mtime
- límite de preview configurable
- si `limit` devuelve solo parte del directorio, el envelope también marca `status=partial` y metadata `truncated=true`

### Stat
- `stat` o `lstat` según `follow_symlinks`

## discover
- devuelve primero un bloque de configuración/alcance
- si está conectado en vivo, recorre `discover_paths`
- límites:
  - `discover_max_depth`
  - `discover_max_entries`
  - `discover_per_directory_limit`
- opción `include_hidden`
- añade notices de truncamiento para evitar exploraciones infinitas o demasiado costosas

## Errores, retries y logging
### Errores mapeados
- auth / host key → `auth_error`
- path inexistente → `read_error`
- timeouts y fallos de transporte → `transient_connection_error`
- fallos de configuración → `config_error`
- errores permanentes de conexión → `permanent_connection_error`

### Retries
Se reutiliza `core.retry` con:
- `max_retries`
- `retry_total_time_budget_seconds`
- `retry_base_delay_seconds`
- `retry_backoff_multiplier`
- `retry_max_delay_seconds`

### Logging
Se redactan:
- `password`
- `passphrase`
- `private_key`
- secretos relacionados

## Configuración recomendada
### Password auth
```json
{
  "host": "sftp.example.com",
  "port": 22,
  "username": "env:SFTP_USERNAME",
  "password": "env:SFTP_PASSWORD",
  "auth_mode": "password",
  "host_key_policy": "reject",
  "known_hosts_path": "/root/.ssh/known_hosts",
  "root_path": "/incoming",
  "test_path": "/incoming",
  "default_path": "/incoming/data.csv"
}
```

### Private key auth
```json
{
  "host": "sftp.example.com",
  "port": 22,
  "username": "trim",
  "private_key_path": "/root/.ssh/id_ed25519",
  "passphrase": "env:SFTP_KEY_PASSPHRASE",
  "auth_mode": "private_key",
  "host_key_policy": "reject",
  "known_hosts_path": "/root/.ssh/known_hosts"
}
```

## Ejemplos
### test
```python
connector.connect(config)
connector.test()
```

### Leer texto
```python
connector.read({
  "operation": "text",
  "path": "/incoming/example.csv",
  "max_bytes": 65536
})
```

### Leer binario
```python
connector.read({
  "operation": "binary",
  "path": "/incoming/blob.bin",
  "max_bytes": 65536
})
```

### Listar directorio
```python
connector.read({
  "operation": "directory",
  "path": "/incoming",
  "limit": 25
})
```

### Stat
```python
connector.read({
  "operation": "stat",
  "path": "/incoming/example.csv"
})
```

## Tests locales cubiertos
La suite unitaria valida localmente:
- connect en dry-run
- connect real con fake `paramiko`
- selección y validación de auth modes
- lectura de texto y binario
- listado de directorios
- discover acotado
- mapeo de errores de auth/path inexistente
- compatibilidad del payload con el schema común

## Pendiente solo por entorno real
Lo único que no puede cerrarse sin entorno real es:
- servidor SFTP vivo
- credenciales reales
- llaves privadas/passphrases reales
- host keys reales y política de confianza exacta
- paths y permisos reales del servidor
- particularidades del servidor destino (OpenSSH, appliance, managed SFTP, chroot, symlinks, etc.)

## Estado final de madurez real
**Madurez local real:** alta.

Queda como conector **implementado y endurecido localmente** para el alcance de `connect/test/read/discover`. La deuda remanente es exclusivamente de validación contra infraestructura SFTP real.

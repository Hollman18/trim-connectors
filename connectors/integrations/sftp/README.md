# sftp

Conector Trim para **SFTP sobre SSH**.

## Decisión de runtime
- **Runtime:** Python
- **Librería elegida:** `paramiko`

### Por qué esta vía
Para este repo, `paramiko` es la opción más razonable porque:
- el repositorio ya es **Python-first**
- SFTP necesita una sesión SSH stateful, host keys, auth por password/clave y operaciones de filesystem remoto
- `paramiko` cubre bien `connect`, `stat`, `listdir_attr`, `open/read` y manejo de claves sin meter un runtime adicional
- permite tests locales con fakes/mocks sin depender de un servidor real

## Qué cubre
- `connect`
- `test`
- `read`
- `discover`
- semántica `partial` cuando una lectura queda truncada por `max_bytes` o un listado queda acotado por `limit`
- auth por `password`, `private_key`, `agent` y `none`
- políticas de host key: `reject`, `auto_add`, `warning`
- lectura de archivos en modo `text` o `binary`
- `stat` de rutas remotas
- listado de directorios
- descubrimiento recursivo acotado con límites configurables
- retries/backoff y errores estructurados

## Qué NO cubre
- escritura/subida de archivos
- delete/rename/mkdir/chmod
- sync bidireccional
- watch de cambios remotos
- validación final contra un servidor real específico

## Config mínima por password
```json
{
  "host": "sftp.example.com",
  "port": 22,
  "username": "env:SFTP_USERNAME",
  "password": "env:SFTP_PASSWORD",
  "auth_mode": "password",
  "host_key_policy": "reject"
}
```

## Config mínima por clave privada
```json
{
  "host": "sftp.example.com",
  "port": 22,
  "username": "trim",
  "private_key_path": "/root/.ssh/id_ed25519",
  "auth_mode": "private_key",
  "host_key_policy": "reject",
  "known_hosts_path": "/root/.ssh/known_hosts"
}
```

## Operaciones de read
### Leer archivo texto
```python
connector.read({
  "operation": "text",
  "path": "/incoming/example.csv",
  "max_bytes": 65536
})
```

### Leer archivo binario
```python
connector.read({
  "operation": "binary",
  "path": "/incoming/image.bin",
  "max_bytes": 32768
})
```

### Ver atributos de una ruta
```python
connector.read({
  "operation": "stat",
  "path": "/incoming/example.csv"
})
```

### Listar directorio
```python
connector.read({
  "operation": "directory",
  "path": "/incoming",
  "limit": 50
})
```

## Test
`test()` valida que la sesión SFTP está operativa y hace `stat()` sobre `test_path` o `root_path`.

## Discover
`discover()` recorre `discover_paths` con límites de profundidad y cantidad para devolver una vista segura del árbol remoto.

## Notas honestas
Localmente queda implementado el conector, pero sin un servidor SFTP real no se puede cerrar:
- credenciales reales
- host keys reales
- permisos reales
- paths/archivos reales
- comportamiento exacto del servidor destino

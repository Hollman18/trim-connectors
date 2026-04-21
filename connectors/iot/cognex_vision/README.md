# cognex_vision

- Category: iot
- Status: implemented-v2
- Runtime: python
- Auth: credentials / bearer / api-key / none over HTTP(S)
- Recommended library: requests

## Summary
`cognex_vision` queda implementado como conector **HTTP/HTTPS northbound configurable** para dispositivos y superficies web de **Cognex In-Sight** y **Cognex DataMan** cuando existe una API o endpoint web accesible desde fuera.

No intenta fingir soporte universal para todas las vías propietarias de Cognex. En esta versión el alcance es deliberado:
- lectura de **health/status**
- lectura de **latest results**
- lectura de **jobs / configuración visible**
- `discover()` con previews acotados de endpoints configurados
- normalización de respuestas **JSON** y **XML**

## Decisión técnica
Se eligió **Python + requests** porque:
- es la vía más portable en Linux dentro de este repo
- permite probar localmente sin hardware real
- sirve para superficies HTTP reales de In-Sight/DataMan o gateways web intermedios
- evita dependencia de SDKs Windows/.NET o fieldbus stacks específicos por modelo

## Fuera de alcance
- EtherNet/IP, PROFINET, Modbus TCP o serial/native mode como canal principal
- SDKs embebidos del vendor
- escrituras, triggers, cambios de job, cambios de firmware
- APIs no HTTP o superficies que requieran librerías propietarias no portables

## Config mínima
```json
{
  "base_url": "https://cognex.local",
  "device_family": "in_sight",
  "dry_run": true
}
```

También se puede construir desde `host`:
```json
{
  "host": "cognex.local",
  "use_tls": true,
  "device_family": "dataman",
  "dry_run": true
}
```

## Auth soportada
### Basic
```json
{
  "base_url": "https://cognex.local",
  "auth_mode": "basic",
  "username": "operator",
  "password": "env:COGNEX_PASSWORD"
}
```

### Bearer
```json
{
  "base_url": "https://cognex.local",
  "auth_mode": "bearer",
  "access_token": "env:COGNEX_TOKEN"
}
```

### API key
```json
{
  "base_url": "https://cognex.local",
  "auth_mode": "api_key",
  "api_key": "env:COGNEX_API_KEY",
  "api_key_header": "X-API-Key"
}
```

## Paths importantes
Todos son configurables para adaptarse a firmware/modelo real:
- `preflight_path` → conectividad base (default `/`)
- `health_path` → health/status
- `results_path` → latest results
- `jobs_path` → jobs / configuración visible
- `discover_paths` → lista de endpoints extra para `discover()`

## read()
Operaciones soportadas:
- `result` / `latest_result`
- `status`
- `job`
- `request` (petición custom controlada)

### Ejemplo: latest result
```json
{
  "operation": "result"
}
```

### Ejemplo: status
```json
{
  "operation": "status"
}
```

### Ejemplo: job
```json
{
  "operation": "job"
}
```

### Ejemplo: request custom
```json
{
  "operation": "request",
  "method": "GET",
  "path": "/api/v1/results/latest",
  "record_path": "results"
}
```

## Profiles
```json
{
  "profiles": {
    "latest": {
      "operation": "result",
      "domain": "quality"
    },
    "status": {
      "operation": "status",
      "domain": "vision"
    }
  }
}
```

Luego:
```json
{
  "profile": "latest"
}
```

## discover()
`discover()` devuelve:
- nota honesta de alcance
- resumen de endpoints configurados
- en `dry_run`, previews sintéticos
- en live, intentos acotados sobre `health_path`, `jobs_path` y `discover_paths`

## Qué falta para validación final
Solo cosas de entorno real:
- endpoint exacto del firmware/modelo concreto
- credenciales/permisos reales
- forma real del payload de resultados/jobs
- confirmación de qué superficie HTTP expone realmente el dispositivo o gateway

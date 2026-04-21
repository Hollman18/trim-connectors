# azure_iot_hub

Conector Trim para **Azure IoT Hub** orientado a la **superficie service-facing** oficial de IoT Hub.

## Decisión de integración
### Vía principal elegida
**Azure IoT Hub REST service API** para operaciones de solo lectura sobre:
- identity registry (`/devices`)
- device twins (`/twins/{id}`)
- SQL-like twin queries (`/devices/query`)
- service statistics (`/statistics/service`)

### Por qué esta vía
Es la opción más razonable para este repo porque:
- encaja perfectamente con la arquitectura Python + `requests` ya usada en conectores HTTP reales del repo
- permite una implementación local honesta de `connect`, `test`, `read` y `discover`
- cubre la parte más defendible de Azure IoT Hub para integraciones backend: inventario, estado, twins y consultas
- evita afirmar soporte falso sobre ingestión de telemetría device-side, AMQP/MQTT, jobs o routing sin un hub real
- evita depender de un SDK específico cuando el REST service API oficial ya cubre bien el alcance necesario y es más simple de testear localmente

## Runtime elegido
**Python + requests**

Motivos:
- es el runtime dominante del repo
- no añade dependencia nueva obligatoria
- simplifica mocks y pruebas unitarias locales
- permite SAS auth, retries, timeouts, logging y normalización de respuestas sin acoplarse a un SDK que aquí no aporta ventaja decisiva

## Qué cubre este conector
### Operaciones implementadas
- `connect`
- `test`
- `read`
- `discover`

### Modos de lectura (`read`)
- `twins_query` → `POST /devices/query`
- `devices_list` → `GET /devices`
- `device_identity` → `GET /devices/{id}`
- `device_twin` → `GET /twins/{id}`
- `service_statistics` → `GET /statistics/service`
- `raw_request` → request HTTP explícito dentro de la service API

### Capacidades adicionales
- auth por `connection_string`
- auth por `shared_access_key_name` + `shared_access_key`
- auth por `sas_token` pre-generado
- renovación automática local del SAS token cuando se usa shared access key
- `profiles`
- `dry_run`
- retries/backoff para errores transitorios
- logging estructurado con redacción de secretos
- mapeo de errores HTTP a códigos del framework
- paginación por continuation token para queries y listados

## Qué NO cubre este conector
No pretende cubrir toda Azure IoT Hub. En particular, **no reclama** soporte local completo para:
- ingestión device-side vía MQTT/AMQP/HTTPS desde dispositivos
- consumo de Event Hub-compatible endpoints
- routing a endpoints externos
- cloud-to-device messaging avanzado
- jobs/scheduled jobs
- direct methods
- module twins / módulos IoT Edge como superficie dedicada
- creación, actualización o borrado de dispositivos/twins

Si más adelante el repo necesita esas superficies, deberían implementarse explícitamente y con tests propios.

## Configuración mínima
### Opción A: connection string service-side
```json
{
  "connection_string": "HostName=my-hub.azure-devices.net;SharedAccessKeyName=iothubowner;SharedAccessKey=BASE64KEY",
  "timeout_seconds": 30
}
```

### Opción B: host + shared access key
```json
{
  "host": "my-hub.azure-devices.net",
  "shared_access_key_name": "iothubowner",
  "shared_access_key": "BASE64KEY",
  "timeout_seconds": 30
}
```

### Opción C: SAS token ya generado
```json
{
  "host": "my-hub.azure-devices.net",
  "auth_mode": "sas_token",
  "sas_token": "SharedAccessSignature sr=my-hub.azure-devices.net&sig=...&se=...&skn=iothubowner"
}
```

## Parámetros relevantes de configuración
- `host`
- `connection_string`
- `auth_mode` = `connection_string` | `shared_access_key` | `sas_token`
- `shared_access_key_name`
- `shared_access_key`
- `sas_token`
- `api_version` (default `2021-04-12`)
- `timeout_seconds`
- `max_retries`
- `token_ttl_seconds`
- `verify_tls`
- `headers`
- `profiles`
- `dry_run`
- `test_mode`
- `test_device_id`
- `test_query`
- `discover_include_service_stats`
- `discover_include_query_preview`
- `discover_query`

## Ejemplos de uso
### 1) Probar conectividad básica
`test()` usa por defecto `service_statistics`.

```python
connector.test()
```

### 2) Leer estadísticas del hub
```python
connector.read({
  "mode": "service_statistics"
})
```

### 3) Obtener identidad de un device
```python
connector.read({
  "mode": "device_identity",
  "device_id": "line-01-sensor-004"
})
```

### 4) Obtener twin de un device
```python
connector.read({
  "mode": "device_twin",
  "device_id": "line-01-sensor-004"
})
```

### 5) Query de twins
```python
connector.read({
  "mode": "twins_query",
  "query": "SELECT deviceId, connectionState, status, tags FROM devices WHERE tags.site = 'A'",
  "page_size": 100,
  "max_pages": 3
})
```

### 6) Listar devices del registry
```python
connector.read({
  "mode": "devices_list",
  "top": 100,
  "max_pages": 2
})
```

### 7) Dry run
```python
connector.read({
  "mode": "device_twin",
  "device_id": "demo-device",
  "dry_run": true
})
```

## Cómo funciona `discover()`
`discover()` devuelve:
1. perfiles configurados
2. capacidades soportadas por el conector
3. opcionalmente `service_statistics`
4. opcionalmente preview de una twin query de muestra

Esto es deliberadamente conservador: Azure IoT Hub no publica un documento OpenAPI autodiscover por hub ni un catálogo universal de dispositivos útil sin credenciales/permisos reales.

## Errores y retries
### Mapeo principal
- `401/403` → `auth_error`
- `404` → `permanent_connection_error`
- `429` → `rate_limit`
- `408/409/412/5xx` → `transient_connection_error`

### Retries
Se aplican retries a errores transitorios con backoff configurable usando la política común del repo.

## Pendiente SOLO por entorno real
Lo único que queda fuera del alcance local es:
- hub real Azure IoT Hub
- credenciales reales / SAS policy real
- permisos reales sobre registry/twins/query
- devices reales
- twins reales
- tags/properties reales
- continuation tokens y payloads reales del tenant

## Estado de madurez
**Implementado localmente de forma realista y defendible** para la superficie service-facing read-only de Azure IoT Hub.

No está en skeleton: ya tiene auth, request building, test, read, discover, dry-run, retries, logging, error mapping, docs y tests locales. La única deuda restante depende del entorno Azure real.

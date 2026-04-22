# cognex_vision

- Category: iot
- Status target after this wave: implemented-v2
- Runtime: python
- Recommended library: requests
- Covered transport: HTTP/HTTPS
- Compatibility status: local validated, remote firmware validation pending

## Qué se investigó y decisión tomada
Las rutas razonables para un conector Cognex externo en este repo eran básicamente estas:

1. **SDKs/clients propietarios del vendor**
   - Problema: suelen ser menos portables, a veces Windows/.NET-first y difíciles de endurecer/localizar sin hardware/licencias.

2. **Fieldbus industrial directo**: EtherNet/IP, PROFINET, Modbus TCP, serial/native mode
   - Realista en planta, pero ya cae más cerca de conectores de protocolo/PLC y depende mucho del modelo, EDS/assemblies, licencia y proyecto concreto.
   - Para un conector `cognex_vision` genérico habría demasiado acoplamiento a hardware específico.

3. **HTTP/HTTPS northbound expuesto por el dispositivo o gateway asociado**
   - Es la vía más portable para este repo.
   - Permite cubrir In-Sight y DataMan cuando existe superficie web/API.
   - Es localmente testeable con mocks.
   - Encaja bien con el patrón de conectores read-only orientados a `connect/test/read/discover`.

**Decisión final:** implementar `cognex_vision` como **conector HTTP/HTTPS configurable y read-only** para superficies northbound de Cognex.

## Runtime elegido
**Python + requests**.

Motivos:
- coherente con el repo y con otros conectores HTTP maduros
- excelente testabilidad local con mocks
- no obliga a SDK propietario
- suficientemente flexible para JSON o XML
- permite retries, timeouts, auth y logging estructurado sin inventar runtime nuevo

## Superficie cubierta
Cobertura explícita:
- **Cognex In-Sight** cuando el dispositivo/gateway expone una superficie HTTP/HTTPS consumible externamente
- **Cognex DataMan** cuando existe una superficie HTTP/HTTPS equivalente
- operaciones read-only de:
  - conectividad/preflight
  - health/status
  - latest result/result payload
  - jobs/recipes/configuración visible
  - discover preview sobre endpoints configurados

## Qué implementa localmente
- `connect()`
  - normalización robusta de `base_url` o `host` + `use_tls` + `port`
  - auth `none`, `basic`, `bearer`, `api_key`
  - preflight HTTP opcional
  - retries/timeouts configurables

- `test()`
  - dry-run de configuración
  - preflight live y metadata útil

- `read()`
  - operaciones `result`, `status`, `job`, `request`
  - request preview sanitizado en dry-run
  - normalización de respuestas JSON y XML
  - extracción configurable de records por `record_path`
  - envelopes compatibles con el contrato del repo

- `discover()`
  - nota honesta de alcance
  - resumen de endpoints configurados
  - preview dry-run
  - ejecución live acotada sobre `health_path`, `jobs_path`, `results_path`, `discover_paths`

- config robusta
  - validación de auth
  - validación de timeouts/retries/bools/lists
  - `profiles`
- metadata de trazabilidad runtime-facing (`query_trace`, `preflight_summary`, `selected_record_path`)
- guardrail para bloquear URLs absolutas cross-host salvo `allow_absolute_urls=true`

- errores/retries/logging
  - mapeo estructurado de 401/403/404/429/5xx
  - `log_event()` con redacción de secretos
  - retries a través del core compartido

## Qué queda explícitamente fuera
- **No** cubre fieldbus/control surfaces como EtherNet/IP, PROFINET, Modbus TCP o serial/native mode
- **No** cubre escrituras, trigger execution, cambio de job, firmware/config pushes
- **No** cubre SDKs propietarios embebidos ni APIs internas no HTTP
- **No** promete una API universal idéntica para todos los firmwares/modelos Cognex

## Config mínima
```json
{
  "base_url": "https://cognex.local",
  "device_family": "in_sight",
  "dry_run": true
}
```

## Config recomendada
```json
{
  "base_url": "https://cognex.local",
  "device_family": "dataman",
  "auth_mode": "basic",
  "username": "env:COGNEX_USER",
  "password": "env:COGNEX_PASSWORD",
  "health_path": "/api/status",
  "results_path": "/api/results/latest",
  "jobs_path": "/api/jobs",
  "discover_paths": ["/api/info", "/api/recipes"],
  "timeout_seconds": 20,
  "max_retries": 3
}
```

## Ejemplos de lectura
### Resultado
```json
{
  "operation": "result"
}
```

### Estado
```json
{
  "operation": "status"
}
```

### Job/config visible
```json
{
  "operation": "job"
}
```

### Request custom
```json
{
  "operation": "request",
  "method": "GET",
  "path": "/api/v1/results/latest",
  "record_path": "results"
}
```

## Deuda remanente aceptable
Solo depende de entorno real:
- dispositivo/gateway Cognex accesible
- endpoints reales del firmware/modelo concreto
- credenciales/permisos reales
- payloads reales de resultados/jobs/status
- confirmación de versión/licencia/superficie disponible

## Estado real de madurez
**implemented-v2 local serio**.

Conclusión honesta:
- sí está implementado de forma útil y testeada localmente
- no está validado todavía contra un equipo Cognex real
- la incertidumbre remanente ya está bien aislada al entorno real, no a trabajo local pendiente

# InfluxDB

## Qué es
Conector Trim para **InfluxDB v2 / Cloud** implementado de forma realista sobre el cliente oficial de Python y la API de consultas Flux.

## Runtime elegido
**Python + `influxdb-client` oficial**

Por qué:
- ya está declarado en `requirements/databases.txt`
- es la integración más defendible para InfluxDB v2 en este repo
- expone cliente autenticado, `query_api()`, `buckets_api()`, `ping()` y `health()`
- permite testear localmente con mocks sin depender de una instancia real
- evita inventar un pseudo-driver casero cuando ya existe un SDK mantenido por InfluxData

## Vía realista investigada
Se eligió el camino **InfluxDB v2 token/org + Flux query API**:
- conexión con `InfluxDBClient(url=..., token=..., org=...)`
- comprobación de reachability con `ping()`
- health/test con `health()` + visibilidad de buckets
- lectura mediante `query_api().query(org=..., query=...)`
- descubrimiento mediante `buckets_api().find_buckets()` y funciones Flux del paquete `schema`:
  - `schema.measurements()`
  - `schema.measurementFieldKeys()`
  - `schema.measurementTagKeys()`

Postura explícita y honesta:
- **no** se afirma compatibilidad real con username/password de InfluxDB v1
- **no** se finge discovery global si el token no puede listar buckets
- **no** se inventa tipado de series o cardinalidad que solo puede conocerse con datos reales

## Capacidades reales implementadas
- `connect`
  - normalización robusta de config
  - soporte `url` o `host` + `use_tls`
  - token/org obligatorios
  - TLS/CA/client cert opcionales
  - `dry_run`
  - `ping()` real con retry/logging
- `test`
  - `ping()`
  - `health()` si está disponible
  - validación de buckets visibles para el token
  - indica si el bucket configurado aparece o no
- `read`
  - modo estructurado seguro que genera Flux real
  - modo raw Flux con guardrails de solo lectura
  - filtros por `measurement`, `fields`, `tags`, `range`
  - `aggregateWindow`
  - `pivot`
  - `limit`
  - `sort` por `_time`
- `discover`
  - lista buckets objetivo
  - adjunta `bucket_id`, `org_id`, `retention_rules` y `bucket_visible` cuando esa metadata está visible para el token
  - enumera measurements por bucket
  - enumera `field_keys` y `tag_keys` por measurement
  - usa `discover_start` y `discover_limit` para evitar discovery explosivo
- errores/retries/logging
  - clasificación auth/transient/permanent
  - logs estructurados con redacción de secretos
  - reintentos sobre conexión y query

## Guardrails de seguridad
- token redacted en logs por el core
- raw Flux bloquea patrones de escritura/side effects:
  - `to()`
  - `experimental.to()`
  - `monitor.notify()`
  - `http.post()`
  - `kafka.to()`
- lecturas estructuradas requieren bucket explícito o configurado
- validación conservadora de identificadores, tiempos y duraciones
- alcance de lectura claro: query API y schema discovery, no administración destructiva

## Config mínima
```json
{
  "url": "https://influxdb.example.com",
  "org": "acme-industrial",
  "token": "env:INFLUXDB_TOKEN",
  "bucket": "plant_telemetry"
}
```

## Config recomendada de producción
```json
{
  "url": "https://influxdb.example.com",
  "org": "acme-industrial",
  "token": "env:INFLUXDB_TOKEN",
  "bucket": "plant_telemetry",
  "timeout": 20,
  "verify_ssl": true,
  "enable_gzip": true,
  "query_tag": "trim-influxdb-connector",
  "default_range_start": "-1h",
  "discover_start": "-30d",
  "discover_limit": 50
}
```

## Ejemplos de lectura
### Lectura estructurada simple
```python
payload = connector.read({
    "bucket": "plant_telemetry",
    "measurement": "line_metrics",
    "fields": ["temperature", "pressure"],
    "tags": {"line": "L1", "asset": "PUMP-01"},
    "start": "-6h",
    "limit": 500
})
```

### Lectura agregada
```python
payload = connector.read({
    "bucket": "plant_telemetry",
    "measurement": "energy",
    "fields": ["kwh"],
    "start": "-7d",
    "aggregate_window": "1h",
    "aggregate_fn": "mean",
    "pivot": true,
    "limit": 200
})
```

### Raw Flux endurecido
```python
payload = connector.read({
    "flux": "from(bucket: \"plant_telemetry\") |> range(start: -1h) |> filter(fn: (r) => r._measurement == \"line_metrics\") |> limit(n: 10)"
})
```

### Dry-run
```python
payload = connector.read({
    "dry_run": true,
    "bucket": "plant_telemetry",
    "measurement": "line_metrics",
    "fields": ["temperature"],
    "start": "-1h"
})
```

## Discovery
`discover()` devuelve buckets objetivo y, para cada bucket, measurements con sus `field_keys` y `tag_keys`.

Notas:
- si configuras `discover_buckets`, el scope queda acotado ahí
- si no hay `discover_buckets`, usa `bucket` configurado
- si tampoco hay `bucket`, intenta listar buckets visibles por el token
- el resultado depende de permisos reales y de la ventana `discover_start`

## Dependencias reales que siguen pendientes fuera del repo
Solo dependen del entorno real:
- instancia InfluxDB v2/Cloud alcanzable
- token real
- org real
- bucket(s) reales
- measurements/series reales
- scopes/permisos reales del token para query/schema discovery

## Comandos útiles
```bash
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_influxdb -v
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.contract.test_registry_and_manifests tests.contract.test_docs_coverage -v
```

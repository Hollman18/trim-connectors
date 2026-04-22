# influxdb

Conector realista para **InfluxDB v2 / Cloud** basado en el cliente oficial `influxdb-client`.

## Estado
- Status: implemented-v2-hardened
- Auth: token
- Runtime: python
- Recommended library: influxdb-client

## Alcance implementado
- `connect`: normaliza config, crea `InfluxDBClient`, hace `ping()` y soporta `dry_run`
- `test`: valida reachability, `health()` y buckets visibles para el token
- `read`: lecturas Flux reales, tanto estructuradas como raw con guardrails de solo lectura
- `discover`: buckets + measurements + field keys + tag keys vía Flux schema helpers, enriqueciendo bucket metadata (`bucket_id`, `org_id`, `retention_rules`, `bucket_visible`) cuando el token puede verla

## Config mínima
```json
{
  "url": "https://influxdb.example.com",
  "org": "acme-industrial",
  "token": "env:INFLUXDB_TOKEN",
  "bucket": "plant_telemetry"
}
```

## Decisión técnica
Se eligió **Python + `influxdb-client` oficial** porque es el camino más directo y sostenible para InfluxDB v2 dentro de este repo. Evita inventar una integración parcial basada solo en HTTP manual y alinea conexión, query y discovery con la superficie real del producto.

## Honestidad de alcance
Lo que ya queda implementado localmente es real.
Lo único que sigue pendiente para validación end-to-end es el entorno:
- instancia real
- token real
- org/bucket reales
- measurements/series reales

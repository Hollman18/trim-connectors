# Redis

## Qué es
Conector Trim para **Redis Streams**. Aunque el `connector_id` del catálogo se mantiene como `redis`, la implementación real está enfocada a streams y no pretende cubrir todas las primitivas de Redis.

## Librería recomendada
- `redis` (`redis-py`)

## Viabilidad técnica
La ruta elegida es Python + `redis-py` porque:
- encaja con la estrategia Python-first del repo
- `redis-py` es la librería estándar de facto
- expone directamente `xread`, `xrange`, `xrevrange`, `xinfo_stream`, `xinfo_groups`, `xinfo_consumers`
- soporta auth ACL, TLS y `Redis.from_url()`
- permite una implementación local robusta sin meter runtimes extra

## Decisión de integración
### Lectura
Se implementa una superficie explícita basada en streams:
- `XREAD` para consumo incremental multi-stream
- `XRANGE` para histórico hacia adelante
- `XREVRANGE` para histórico inverso
- `XINFO STREAM` para metadatos del stream
- `XINFO GROUPS` para grupos
- `XINFO CONSUMERS` para consumidores dentro de un grupo

### Discovery
Redis no ofrece un "listar streams" nativo. La estrategia defendible implementada es:
1. `SCAN` con patrones configurables
2. `TYPE` por clave candidata
3. filtrar solo `stream`
4. enriquecer con `XINFO STREAM` y `XINFO GROUPS`
5. devolver `first_entry` / `last_entry` ya normalizados al mismo shape runtime que usa `read()`, más `group_count` y `consumer_count`

Es una estrategia realista, acotada y alineada con operación real en Redis.

## Capacidades reales
- `connect`: validación de config, construcción del cliente, `PING`, URL o host/port
  - cuando se usa `url`, la metadata runtime/source se normaliza sin exponer credenciales embebidas y conserva host/port/db/SSL efectivos
- `test`: `PING` + `INFO server`
- `read`: `xread`, `xrange`, `xrevrange`, `xinfo_stream`, `xinfo_groups`, `xinfo_consumers`
- `discover`: inventario de streams con `SCAN` + `TYPE` + `XINFO`

## Guardrails
- validación fuerte de enteros, booleanos y strings
- rechazo de config inconsistente (`url` junto con `host`, media config TLS, etc.)
- no implementa escrituras ni mutaciones de streams
- resultados normalizados a JSON común del repo
- clasificación estructurada de errores auth / transient / permanent
- logging por eventos para connect/read/test/discover

## Configuración mínima
Ver `connectors/databases/redis/config.json`.

## Configuración recomendada
```json
{
  "host": "redis.internal",
  "port": 6379,
  "db": 0,
  "username": "trim_reader",
  "password": "env:REDIS_PASSWORD",
  "socket_timeout": 10,
  "socket_connect_timeout": 10,
  "health_check_interval": 30,
  "retry_on_timeout": true,
  "ssl": true,
  "ssl_check_hostname": true,
  "ssl_cert_reqs": "required",
  "ssl_ca_certs": "/etc/ssl/certs/redis-ca.pem",
  "client_name": "trim-redis-streams-connector",
  "decode_responses": true,
  "stream_patterns": ["streams:*", "plant:*"],
  "discover_count": 100,
  "discover_max_streams": 50,
  "read_count": 100,
  "block_ms": 0
}
```

## Ejemplos
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector redis --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/validate_schema.py --connector redis
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_redis -v
```

## Cobertura real vs no cubierta
### Cubierto
- conexión síncrona a Redis standalone
- auth ACL básica
- TLS básico soportado por `redis-py`
- streams: lectura incremental, histórico y metadatos
- discovery razonable de streams visibles por la cuenta

### No cubierto aún
- Redis Cluster endurecido
- Sentinel
- operaciones write/ack/reclaim de consumer groups
- `XPENDING`, `XCLAIM`, `XAUTOCLAIM`
- streaming continuo tipo daemon / long-poll worker
- validación contra Redis real con ACLs reales y streams reales

## Errores comunes
- dependencia `redis` no instalada
- credenciales ACL erróneas
- permisos insuficientes sobre `SCAN`, `TYPE`, `XREAD`, `XRANGE`, `XINFO`
- no existen streams bajo los patrones configurados
- TLS/CA incorrectos

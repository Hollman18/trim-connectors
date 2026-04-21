# PostgreSQL

## Qué es
Conector Trim para PostgreSQL endurecido para lecturas empresariales/industriales con foco en seguridad, solo lectura y descubrimiento de catálogo.

## Librería recomendada
- `psycopg` (psycopg3)
- Producción: preferible `psycopg[c]` cuando se quiere enlazar con `libpq/libssl` del sistema
- Despliegues sencillos: `psycopg[binary]`

## Viabilidad técnica
La elección de `psycopg` es correcta y sostenible:
- proyecto actual y mantenido
- soporte para PostgreSQL moderno
- soporte de TLS/libpq y parámetros de conexión enterprise
- binding de parámetros seguro
- control de prepared statements útil para PgBouncer/pooling

## Tipo de autenticación
- credentials
- también admite DSN si el despliegue lo requiere

## Capacidades reales
- `connect`: conexión con validación de config, TLS y timeouts
- `test`: verificación real con `SELECT current_database(), current_user, version()`
- `read`: consultas solo lectura con guardrails y parámetros
- `discover`: descubrimiento de schemas/tablas/vistas/columnas desde `information_schema`

## Guardrails de seguridad
- rechaza SQL mutante (`INSERT/UPDATE/DELETE/DROP/...`)
- rechaza múltiples sentencias en una sola ejecución
- rechaza comentarios en SQL raw para evitar ambigüedad u ofuscación en modo endurecido
- bloquea `SELECT ... INTO ...` y cláusulas de locking (`FOR UPDATE`, `FOR SHARE`, etc.)
- bloquea funciones sensibles del servidor (`pg_read_file`, `pg_read_binary_file`, `pg_ls_dir`, `pg_stat_file`, `pg_sleep`, `pg_terminate_backend`, `lo_import`, `lo_export`, `dblink_connect`, etc.)
- soporta parámetros `params` / `named_params` con validación de tipo
- modo estructurado `table/columns/where/order_by/limit` para evitar SQL ad hoc
- `statement_timeout` por defecto
- transacción read-only por defecto
- validación estricta de `search_path` para evitar inyección en opciones de conexión
- si se usa certificado cliente, exige par `sslcert` + `sslkey`

## Configuración mínima
Ver `connectors/databases/postgresql/config.json`.

## Configuración recomendada de producción
```json
{
  "host": "db.example.internal",
  "port": 5432,
  "dbname": "plant",
  "user": "trim_reader",
  "password": "env:POSTGRES_PASSWORD",
  "connect_timeout": 10,
  "statement_timeout_ms": 30000,
  "sslmode": "verify-full",
  "sslrootcert": "/etc/ssl/certs/postgres-ca.pem",
  "application_name": "trim-postgresql-connector",
  "readonly": true,
  "autocommit": true,
  "prepare_threshold": null,
  "discover_limit": 100
}
```

## Ejemplos
```bash
python3 scripts/test_connector.py --connector postgresql --dry-run
python3 scripts/validate_schema.py --connector postgresql
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_postgresql -v
```

## Lecturas recomendadas
### SQL parametrizado
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM public.assets WHERE line_id = %s LIMIT %s",
    "params": ["LINE-01", 100]
})
```

### Select estructurado
```python
payload = connector.read({
    "schema": "public",
    "table": "assets",
    "columns": ["asset_id", "status", "updated_at"],
    "where": {"line_id": "LINE-01", "retired_at": None},
    "order_by": [{"column": "updated_at", "direction": "DESC"}],
    "limit": 100
})
```

## JSON esperado
Devuelve el schema común con `connector`, `status`, `source`, `timestamp`, `data`, `elapsed_seconds`, `error`.

## Errores comunes
- `psycopg` no instalado
- credenciales inválidas
- firewall / DNS / timeout / rechazo de conexión
- validación TLS incompleta
- permisos insuficientes sobre tablas o `information_schema`
- query rechazada por no ser solo lectura o por invocar funciones sensibles del servidor

# Snowflake

## Qué es
Conector Trim para Snowflake orientado a lectura segura con implementación local seria, guardrails de solo lectura, prueba de conexión y descubrimiento de catálogo acotado por base de datos.

## Librería recomendada
- `snowflake-connector-python`

## Viabilidad técnica
La vía más razonable para este repo es usar el conector oficial de Snowflake para Python:
- DB-API maduro y mantenido por Snowflake
- soporte nativo para password auth, key-pair, OAuth y flujos SSO manejados por el driver
- timeouts de login/red/socket, parámetros de sesión, soporte TLS/OCSP, y binding de parámetros
- evita reinventar el protocolo de conexión de Snowflake sobre HTTP/REST de forma frágil

## Tipo de autenticación
- credentials
- soporta password clásico
- soporta key-pair (`private_key_file` / `private_key_file_pwd`)
- soporta `authenticator: oauth`
- soporta `externalbrowser` y otros autenticadores soportados por el driver oficial

## Capacidades reales
- `connect`: validación de config + conexión mediante `snowflake.connector.connect`
- `test`: verificación real con `CURRENT_ACCOUNT`, `CURRENT_USER`, `CURRENT_ROLE`, `CURRENT_WAREHOUSE`, `CURRENT_DATABASE`, `CURRENT_SCHEMA`
- `read`: SQL raw parametrizado o select estructurado, con guardrails de solo lectura
- `discover`: descubrimiento de tablas/vistas/columnas desde `<database>.INFORMATION_SCHEMA.TABLES/COLUMNS`

## Guardrails de seguridad
- rechaza SQL mutante (`INSERT/UPDATE/DELETE/MERGE/COPY/PUT/GET/DROP/ALTER/CREATE/CALL/...`)
- rechaza múltiples sentencias en una sola ejecución
- rechaza comentarios en SQL raw para evitar ambigüedad u ofuscación
- bloquea patrones procedurales/sensibles como `EXECUTE IMMEDIATE` y `SYSTEM$...`
- soporta parámetros `params` / `named_params`
- modo estructurado `database/schema/table/columns/where/order_by/limit`
- validación estricta de identificadores para evitar inyección por nombres de objetos
- mantiene OCSP habilitado por defecto (`insecure_mode: false`)

## Configuración mínima
Ver `connectors/databases/snowflake/config.json`.

## Configuración recomendada
```json
{
  "account": "myorg-myaccount",
  "user": "trim_reader",
  "password": "env:SNOWFLAKE_PASSWORD",
  "warehouse": "COMPUTE_WH",
  "database": "ANALYTICS",
  "schema": "PUBLIC",
  "role": "TRIM_READER",
  "application": "trim-snowflake-connector",
  "login_timeout": 20,
  "network_timeout": 60,
  "socket_timeout": 60,
  "validate_default_parameters": true,
  "paramstyle": "pyformat",
  "client_session_keep_alive": false,
  "discover_limit": 100,
  "discover_databases": ["ANALYTICS"],
  "session_parameters": {
    "QUERY_TAG": "trim-snowflake-connector"
  }
}
```

## Ejemplos
```bash
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_snowflake -v
python3 scripts/validate_schema.py --connector snowflake
```

## Lecturas recomendadas
### SQL parametrizado
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM ANALYTICS.PUBLIC.ASSETS WHERE line_id = %s LIMIT %s",
    "params": ["LINE-01", 100]
})
```

### SQL parametrizado con named params
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM ANALYTICS.PUBLIC.ASSETS WHERE asset_id = %(asset_id)s",
    "named_params": {"asset_id": "A-1"}
})
```

### Select estructurado
```python
payload = connector.read({
    "database": "ANALYTICS",
    "schema": "PUBLIC",
    "table": "ASSETS",
    "columns": ["ASSET_ID", "STATUS"],
    "where": {"LINE_ID": "LINE-01"},
    "order_by": [{"column": "ASSET_ID", "direction": "ASC"}],
    "limit": 100
})
```

## Descubrimiento
`discover()` no promete discovery global de toda la cuenta sin scope explícito.

Comportamiento actual:
- usa `discover_databases` si se define
- si no, usa `database`
- si no hay ninguna de las dos, devuelve una pista de configuración en vez de afirmar soporte global no validado

## Errores comunes
- `snowflake-connector-python` no instalado
- credenciales inválidas
- token OAuth inválido o expirado
- clave privada / passphrase / public key del usuario no alineadas
- warehouse/database/schema/role inexistentes o sin permisos
- permisos insuficientes para `INFORMATION_SCHEMA`
- salida de red o DNS bloqueada hacia Snowflake
- query rechazada por guardrails de solo lectura

## Estado honesto
Madurez local fuerte. Apto para fase lab/piloto controlado. No debe promocionarse a production-ready sin validación real sobre cuenta Snowflake, auth real, warehouse real, base/schema reales y permisos reales.

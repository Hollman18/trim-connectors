# MySQL / MariaDB

## Qué es
Conector Trim para MySQL y MariaDB endurecido para lecturas empresariales/industriales con foco en solo lectura, parametrización segura, TLS y descubrimiento de catálogo.

## Librería recomendada
- `PyMySQL`

## Viabilidad técnica
La elección de `PyMySQL` es la más razonable para este repo hoy:
- Python puro, fácil de instalar y mockear localmente
- licencia permisiva y despliegue simple
- soporte suficiente para autenticación por usuario/contraseña, TLS, timeouts y parámetros
- funciona bien para el patrón de Trim de `connect/test/read/discover`

Nota honesta:
- MySQL y MariaDB comparten protocolo en gran parte, pero no son idénticos
- hay diferencias reales posibles en plugins de autenticación, TLS, proxies, managed services y metadatos
- por eso el conector queda **muy fuerte a nivel local**, pero todavía necesita validación contra instancia real antes de claims de producción

## Tipo de autenticación
- `credentials`
- aliases soportados: `user` o `username`
- base opcional: `database`, `dbname` o `db`

## Capacidades reales
- `connect`: validación de config, timeouts, TLS y apertura de sesión con `PyMySQL`
- `test`: verificación real con `DATABASE()`, `CURRENT_USER()`, `VERSION()` y `@@version_comment`
- `read`: SQL solo lectura endurecido o modo estructurado `table/columns/where/order_by/limit`
- `discover`: enumeración de schemas/tablas/vistas/columnas vía `information_schema`

## Guardrails de seguridad
- rechaza SQL mutante (`INSERT/UPDATE/DELETE/REPLACE/DROP/ALTER/...`)
- rechaza múltiples sentencias en una sola ejecución
- rechaza comentarios en SQL raw (`--`, `#`, `/* */`)
- bloquea `FOR UPDATE`, `LOCK IN SHARE MODE`, `INTO OUTFILE`, `INTO DUMPFILE`
- bloquea funciones de riesgo como `LOAD_FILE()`, `SLEEP()`, `BENCHMARK()`, `GET_LOCK()` y variantes relacionadas
- soporta parámetros `params` y `named_params`
- soporta modo estructurado para reducir SQL ad hoc
- bloquea `init_command` personalizado en modo endurecido
- intenta fijar `SET SESSION TRANSACTION READ ONLY` al conectar cuando `readonly=true`

Importante:
- la protección principal es por validación de SQL y postura de lectura segura
- la garantía final de permisos reales depende del usuario/rol real del servidor

## Configuración mínima
Ver `connectors/databases/mysql_mariadb/config.json`.

## Configuración recomendada
```json
{
  "host": "db.example.internal",
  "port": 3306,
  "database": "plant",
  "user": "trim_reader",
  "password": "env:MYSQL_PASSWORD",
  "connect_timeout": 10,
  "read_timeout": 30,
  "write_timeout": 30,
  "charset": "utf8mb4",
  "readonly": true,
  "autocommit": true,
  "ssl_verify_cert": true,
  "ssl_verify_identity": true,
  "ssl_ca": "/etc/ssl/certs/mysql-ca.pem",
  "discover_limit": 100
}
```

## TLS
Campos soportados:
- `ssl_disabled`
- `ssl_verify_cert`
- `ssl_verify_identity`
- `ssl_ca`
- `ssl_cert`
- `ssl_key`
- `ssl_cipher`
- `tls_versions`
- `server_public_key`

Reglas endurecidas:
- si `ssl_verify_identity=true`, entonces `ssl_verify_cert` también debe ser `true`
- si `ssl_verify_cert=true`, entonces `ssl_ca` es obligatorio
- si se usa certificado cliente, se exige el par `ssl_cert` + `ssl_key`
- `ssl_disabled=true` no puede mezclarse con opciones TLS activas

## Ejemplos
```bash
python3 scripts/test_connector.py --connector mysql_mariadb --dry-run
python3 scripts/validate_schema.py --connector mysql_mariadb
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_mysql_mariadb -v
```

## Lecturas recomendadas
### SQL parametrizado posicional
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM assets WHERE line_id = %s LIMIT %s",
    "params": ["LINE-01", 100]
})
```

### SQL parametrizado nominal
```python
payload = connector.read({
    "sql": "SELECT asset_id, status FROM assets WHERE asset_id = %(asset_id)s",
    "named_params": {"asset_id": "A-1"}
})
```

### Select estructurado
```python
payload = connector.read({
    "schema": "plant",
    "table": "assets",
    "columns": ["asset_id", "status", "updated_at"],
    "where": {"line_id": "LINE-01", "retired_at": None},
    "order_by": [{"column": "updated_at", "direction": "DESC"}],
    "limit": 100
})
```

## Discover
`discover()` agrupa schemas/tablas/vistas/columnas desde `information_schema`.
Por defecto excluye:
- `information_schema`
- `mysql`
- `performance_schema`
- `sys`

## Limitaciones honestas
Pendiente de validación real:
- diferencias exactas entre MySQL 5.7/8.x y MariaDB 10.x/11.x
- compatibilidad de plugins de autenticación específicos
- comportamiento real con RDS/Aurora/Cloud SQL/Azure Database for MySQL, proxies y túneles
- permisos reales de discovery y alcance real de `SET SESSION TRANSACTION READ ONLY`

## Errores comunes
- `PyMySQL` no instalado
- credenciales inválidas
- DNS / firewall / timeout / rechazo de conexión
- CA/certificados TLS mal configurados
- plugin de autenticación no soportado por el entorno concreto
- permisos insuficientes sobre tablas o `information_schema`
- query rechazada por no ser solo lectura o por invocar funciones/cláusulas peligrosas

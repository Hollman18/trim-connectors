# SAP HANA

## Qué es
Conector Trim para SAP HANA orientado a lectura segura con el driver oficial Python `hdbcli` del SAP HANA Client.

## Qué investigué
La decisión técnica se apoyó en las vías reales de integración disponibles para SAP HANA:
- **`hdbcli`**: driver oficial Python DB-API (PEP 249) distribuido con SAP HANA Client / PyPI. Es la opción razonable para este repo por soporte oficial, compatibilidad enterprise y binding de parámetros.
- **Alternativas no elegidas**: wrappers comunitarios o drivers menos mantenidos no aportan mejor encaje aquí y elevan riesgo operativo/licencias/compatibilidad.
- **Autenticación**: el driver trabaja bien con credenciales básicas `address/port/user/password`; el conector se centra en eso porque es lo verificable localmente sin depender de un landscape SAP real.
- **TLS**: el stack de HANA soporta `encrypt`, validación de certificado y trust store; el conector expone estos campos y endurece combinaciones inválidas.
- **Seguridad de query**: se priorizó postura read-only. Se permiten consultas `SELECT/WITH/EXPLAIN` y se bloquean patrones mutantes o ambiguos.
- **Discovery**: HANA expone catálogo mediante vistas del esquema `SYS`, especialmente `SYS.TABLES`, `SYS.TABLE_COLUMNS`, `SYS.VIEWS` y `SYS.VIEW_COLUMNS`, que se usan para discovery.

Referencia pública comprobada localmente durante la investigación:
- PyPI `hdbcli`: indica que implementa PEP 249, que en HANA Cloud el puerto típico es `443`, y muestra binding posicional `?` y named parameters `:name`.

## Runtime / librería elegidos
- **Runtime**: Python
- **Librería**: `hdbcli`

### Por qué
- el repo ya está estructurado alrededor de conectores Python
- el contrato base (`BaseConnector`, schema común, unittest) ya está en Python
- `hdbcli` es la vía oficial y sostenible para SAP HANA
- permite conexión DB-API, parámetros, cursores y opciones de red/TLS útiles para enterprise

## Capacidades reales implementadas
- `connect`: validación robusta de config, alias `username -> user`, selección de puerto, TLS, trust store, hostname validation, current schema, reconnect, timeouts y dry-run
- `test`: health check realista sobre `DUMMY` devolviendo `CURRENT_USER`, `CURRENT_SCHEMA` y `CURRENT_UTCTIMESTAMP`
- `read`: dos modos
  - SQL raw endurecido con parámetros posicionales o nombrados
  - select estructurado (`schema/table/columns/where/order_by/limit`)
- `discover`: catálogo de tablas y vistas desde `SYS.TABLES/SYS.TABLE_COLUMNS` y `SYS.VIEWS/SYS.VIEW_COLUMNS`, con `discover_schemas` para acotar scope cuando los permisos de catálogo son parciales
- `logging`: eventos `sap_hana.connect|read|test|discover.(start|ok|error)`
- `retry`: reutiliza la política común del repo y clasifica errores transitorios/permanentes/auth
- `docs`: configuración mínima, recomendada, límites reales y postura de seguridad
- `manifest`: actualizado a estado coherente con soporte y notas reales
- `tests`: suite unitaria dedicada cubriendo dry-run, TLS, alias de config, guardrails SQL, read, test y discover

## Guardrails de seguridad
- solo acepta SQL cuyo prefijo sea `SELECT`, `WITH` o `EXPLAIN`
- rechaza comentarios SQL en modo raw endurecido
- rechaza múltiples sentencias
- bloquea tokens de mutación/control (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, `GRANT`, `REVOKE`, `CALL`, `MERGE`, `UPSERT`, `IMPORT`, `EXPORT`, `BACKUP`, `RESTORE`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `LOCK`, `SET SCHEMA`, `SET TRANSACTION`, `INTO`)
- bloquea cláusulas de locking y patrones imperativos/dudosos (`FOR UPDATE`, `FOR SHARE LOCK`, `EXECUTE IMMEDIATE`, etc.)
- el modo estructurado valida identificadores antes de quotearlos y hace binding de parámetros con `?`
- no se prometen escrituras ni DDL

## Configuración mínima
Ver `connectors/databases/sap_hana/config.json`.

```json
{
  "host": "hana.example.internal",
  "port": 39015,
  "user": "TRIM_READER",
  "password": "env:HANA_PASSWORD"
}
```

## Configuración recomendada de producción
```json
{
  "host": "hana.example.internal",
  "port": 443,
  "user": "TRIM_READER",
  "password": "env:HANA_PASSWORD",
  "current_schema": "PLANT",
  "discover_schemas": ["PLANT"],
  "connect_timeout": 10,
  "communication_timeout": 30,
  "encrypt": true,
  "ssl_validate_certificate": true,
  "ssl_trust_store": "/etc/ssl/certs/hana-ca.pem",
  "ssl_hostname_in_certificate": "hana.example.internal",
  "readonly": true,
  "autocommit": false,
  "discover_limit": 100
}
```

## Ejemplos
```bash
python3 scripts/test_connector.py --connector sap_hana --dry-run
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_sap_hana -v
```

### SQL parametrizado
```python
payload = connector.read({
    "sql": "SELECT ASSET_ID, STATUS FROM PLANT.ASSETS WHERE LINE_ID = ? LIMIT ?",
    "params": ["LINE-01", 100]
})
```

### SQL parametrizado nombrado
```python
payload = connector.read({
    "sql": "SELECT ASSET_ID, STATUS FROM PLANT.ASSETS WHERE ASSET_ID = :asset_id",
    "named_params": {"asset_id": "A-1"}
})
```

### Select estructurado
```python
payload = connector.read({
    "schema": "PLANT",
    "table": "ASSETS",
    "columns": ["ASSET_ID", "STATUS", "UPDATED_AT"],
    "where": {"LINE_ID": "LINE-01", "RETIRED_AT": None},
    "order_by": [{"column": "UPDATED_AT", "direction": "DESC"}],
    "limit": 100
})
```

## Errores comunes
- `hdbcli` no instalado localmente
- host/puerto erróneos
- credenciales inválidas o usuario bloqueado
- cifrado/certificados mal configurados
- falta de permisos sobre objetos del esquema o vistas `SYS.*` de catálogo
- query rechazada por no ser claramente solo lectura

## Límites honestos
Este conector queda **localmente implementado** pero no puede declarar validación end-to-end sin un landscape SAP HANA real. Lo pendiente por entorno real es únicamente:
- instancia HANA real accesible
- credenciales reales
- permisos reales
- TLS/certificados reales
- esquemas/tablas/vistas reales

Fuera de eso, la pieza local del repo queda cerrada: contrato, código, manifiesto, docs y tests.
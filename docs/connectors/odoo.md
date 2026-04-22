# odoo

## Resumen
Conector ERP para **Odoo** orientado a la **External API oficial** sobre **XML-RPC**.

## Qué se investigó

### 1) API externa oficial de Odoo
La documentación pública de Odoo describe la **External API** sobre los endpoints:
- `/xmlrpc/2/common`
- `/xmlrpc/2/object`

Con esa API se autentica el usuario y luego se ejecutan métodos de modelos mediante `execute_kw`, incluyendo operaciones como:
- `search`
- `search_count`
- `read`
- `search_read`
- `fields_get`

Eso encaja muy bien con el contrato común del repo para `connect`, `test`, `read` y `discover`.

### 2) API keys
La documentación pública también indica soporte de **API keys** en Odoo moderno; operacionalmente se usan como sustituto de la contraseña para webservices. Por eso el conector acepta `api_key` como alternativa a `password`.

### 3) Restricción importante de plan/licencia
La misma documentación pública indica que el acceso a la External API **no está disponible en todos los planes** de Odoo. Eso es una limitación real de campo y hay que decirla sin maquillaje.

### 4) Decisión de runtime/dependencias
Se elige **Python stdlib (`xmlrpc.client`)** como implementación principal.

Motivos:
- evita depender de `odoorpc` sin necesidad real
- reduce superficie de compliance/licencias/dependencias
- mejora portabilidad del repo
- se testea bien localmente con mocks

## Runtime elegido
- **Runtime:** Python
- **Librería principal:** `xmlrpc.client` (stdlib)

## Capacidades implementadas
- `connect`
- `test`
- `read`
- `discover`
- `search_read`
- `search`
- `search_count`
- `read` por ids
- `fields_get`
- `execute_kw` genérico para lectura/introspección
- perfiles (`profiles`)
- `dry_run`
- metadata con preview del request efectivo
- mapping amigable de resultados de `search` (`[{"id": ...}]` en vez de escalares sueltos)
- retries en fallos transitorios
- logging con redacción de secretos

## Seguridad y límites deliberados
`read()` soporta `execute_kw` genérico, pero **bloquea por defecto métodos mutantes** (`create`, `write`, `unlink`, etc.) para no colar side effects accidentalmente en una API pensada aquí como superficie de lectura/inspección. Si alguien realmente quiere ese comportamiento, debe hacerlo explícito con `allow_mutation=true`.

## Configuración mínima
```json
{
  "base_url": "https://mycompany.odoo.com",
  "database": "mycompany",
  "username": "admin",
  "password": "env:ODOO_PASSWORD"
}
```

Con API key:
```json
{
  "base_url": "https://mycompany.odoo.com",
  "database": "mycompany",
  "username": "admin",
  "api_key": "env:ODOO_API_KEY"
}
```

## Ejemplos

### Leer partners empresa
```json
{
  "mode": "search_read",
  "model": "res.partner",
  "domain": [["is_company", "=", true]],
  "fields": ["name", "email", "country_id"],
  "limit": 10,
  "order": "name asc"
}
```

### Contar órdenes de venta
```json
{
  "mode": "search_count",
  "model": "sale.order",
  "domain": [["state", "not in", ["cancel"]]]
}
```

### Descubrir campos de `mrp.production`
```json
{
  "mode": "fields_get",
  "model": "mrp.production",
  "attributes": ["string", "help", "type", "required", "readonly"]
}
```

## Qué hace `test()`
`test()`:
1. vuelve a consultar `version()` en `/xmlrpc/2/common`
2. ejecuta `check_access_rights('read', raise_exception=False)` sobre un modelo configurable (`healthcheck_model`, por defecto `res.partner`)

Eso verifica conectividad útil sin fingir validación profunda de modelos/campos del cliente.

## Qué hace `discover()`
- lista perfiles configurados
- devuelve resumen de versión
- lista un preview de `ir.model`
- opcionalmente hace `fields_get` para los modelos de `discover_models`

## Compliance / licencias / dependencias
- implementación principal con **stdlib de Python**, sin dependencia runtime third-party específica de Odoo
- se elimina la recomendación previa a `odoorpc` como librería principal porque no era necesaria
- el riesgo de compliance principal ya no está en la librería cliente sino en el **producto/licencia/plan Odoo del tenant real** y en sus permisos de API

## Estado honesto de madurez
**implemented-v2-hardened** a nivel local.

Eso significa:
- implementación real en repo
- docs coherentes
- tests unitarios con mocks
- manifest actualizado
- listo para validación con entorno real

Todavía **no** significa:
- `lab-tested`
- `field-tested`
- `production-ready`

## Pendiente real
Solo queda pendiente la validación contra una instancia Odoo real para confirmar:
- disponibilidad real de la External API según plan/licencia
- credenciales o API key reales
- permisos reales por modelo/campo
- comportamiento de modelos customizados
- compatibilidad real con el despliegue del cliente

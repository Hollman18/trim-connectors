# Odoo

Conector ERP para **Odoo** usando la **External API oficial sobre XML-RPC**.

## Decisión de runtime
Se implementa en **Python** con la librería estándar `xmlrpc.client`.

No uso `odoorpc` como dependencia principal porque aquí no hace falta: la API oficial ya es accesible con stdlib, se reduce superficie de dependencias/licencias y mejora la portabilidad del repo.

## Qué cubre
- `connect`
- `test`
- `read`
- `discover`
- `search_read`
- `search`
- `search_count`
- `read`
- `fields_get`
- perfiles (`profiles`)
- `dry_run`
- redacción de secretos en logs
- retries sobre errores transitorios de red/protocolo

## Base técnica elegida
### Vía principal
**XML-RPC** contra:
- `/xmlrpc/2/common`
- `/xmlrpc/2/object`

Motivos:
- es la vía oficial y documentada de API externa de Odoo
- encaja muy bien con el runtime Python del repo
- permite pruebas locales con mocks sin depender de una instancia real
- evita meter una dependencia third-party innecesaria

## Nota importante de producto/licenciamiento Odoo
La documentación pública de Odoo indica que el acceso a la **External API** depende del plan/producto y **no está disponible en todos los planes**. Por tanto, este conector puede estar perfectamente implementado localmente y aun así fallar en campo si el tenant/plan del cliente no expone la API externa.

## Configuración mínima
```json
{
  "base_url": "https://mycompany.odoo.com",
  "database": "mycompany",
  "username": "admin",
  "password": "env:ODOO_PASSWORD",
  "verify_tls": true
}
```

También se puede usar `api_key` en lugar de `password`.

## Ejemplos

### search_read de partners
```python
connector.read({
  "mode": "search_read",
  "model": "res.partner",
  "domain": [["is_company", "=", True]],
  "fields": ["name", "email", "country_id"],
  "limit": 10,
  "order": "name asc"
})
```

### search_count
```python
connector.read({
  "mode": "search_count",
  "model": "res.partner",
  "domain": [["customer_rank", ">", 0]]
})
```

### read por ids
```python
connector.read({
  "mode": "read",
  "model": "sale.order",
  "ids": [1, 2, 3],
  "fields": ["name", "partner_id", "state", "amount_total"]
})
```

### fields_get
```python
connector.read({
  "mode": "fields_get",
  "model": "mrp.production",
  "attributes": ["string", "help", "type", "required", "readonly"]
})
```

### Perfil reusable
```json
{
  "profiles": {
    "customers": {
      "mode": "search_read",
      "model": "res.partner",
      "domain": [["customer_rank", ">", 0]],
      "fields": ["name", "email", "phone"],
      "limit": 100,
      "order": "name asc"
    }
  }
}
```

Luego:
```python
connector.read({"profile": "customers"})
```

## Discover
`discover()` devuelve:
1. perfiles configurados
2. resumen de versión/servidor
3. preview de `ir.model`
4. opcionalmente `fields_get` para modelos listados en `discover_models`

## Límite honesto de madurez
Este conector queda fuerte a nivel local, pero **no** puedo afirmar desde aquí:
- que el tenant del cliente tenga la External API habilitada por plan/licencia
- que el usuario/API key tenga permisos reales sobre cada modelo/campo
- que todos los modelos custom del cliente respondan igual que en una instalación estándar
- que la base de datos, SSO, reverse proxy o hardening del despliegue real permitan XML-RPC sin restricciones

## Estado real
**implemented-v2-hardened** a nivel local.

Pendiente únicamente la validación contra una instancia Odoo real con:
- URL real
- database real
- usuario o API key real
- permisos reales
- modelos/customizaciones reales

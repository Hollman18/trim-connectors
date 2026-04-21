# Siesa

## Resumen
Conector ERP para **Siesa** implementado en **Python + requests** con soporte para superficies **REST/HTTP** y **SOAP** realmente expuestas por el cliente.

La decisión aquí es deliberadamente honesta: no se fijan endpoints “oficiales” universales de Siesa porque desde este entorno no apareció una superficie pública de developer portal/documentación técnica estable y resolvible que permita hacerlo sin especulación.

## Investigación resumida

### Señales públicas encontradas
- `https://www.siesa.com/` sí es accesible públicamente.
- Las páginas públicas del sitio muestran a **Siesa Enterprise** como ERP amplio y mencionan módulos integrados como **CRM**, **E-commerce B2B**, manufactura, nómina y gestión comercial.
- En el HTML público del sitio aparecen endpoints WordPress (`/wp-json/...`), pero eso pertenece al sitio web corporativo y **no** constituye evidencia válida de una API ERP pública para integración operativa.

### Señales públicas no confirmadas desde este entorno
- Hosts como `developer.siesa.com` y `ayudasiesa.siesa.com` **no resolvieron** desde esta sesión.
- Por tanto, no fue posible sostener con evidencia fuerte un catálogo público y estable de endpoints ERP Siesa listo para hardcodear en el repo.

## Decisión técnica
Se elige un conector **Siesa configurable por despliegue** con dos superficies realistas:

1. **REST/HTTP** cuando el cliente o partner expone APIs/gateways propios.
2. **SOAP** cuando el entorno Siesa mantiene servicios legacy o middleware SOAP.

No se eligió una implementación basada en SDK propietario ni acceso directo a base de datos como camino principal porque:
- no había evidencia pública suficiente para fijar un SDK concreto aquí
- el repo es Python-first y favorece superficies de red testeables
- un conector DB-SQL “Siesa” sería menos honesto si no conocemos con certeza el motor, esquema y contrato por versión

## Alcance real implementado
- `connect`
- `test`
- `read`
- `discover`
- modo `rest`
- modo `soap`
- auth `basic`, `bearer`, `custom_header`, `none`
- perfiles reutilizables
- paginación `next_link` y `offset_limit`
- `dry_run` para previsualizar requests sin ejecutar
- parseo de JSON, texto, binario y XML SOAP
- logging estructurado
- redacción de secretos en logs
- retries sobre errores transitorios

## Runtime y dependencias
- **Runtime:** Python
- **Librería principal:** `requests`
- **Dependencias nuevas añadidas:** ninguna

## Compliance / licencias
- No se añadieron SDKs propietarios de Siesa.
- No se redistribuyen binarios cerrados.
- La implementación se apoya solo en librerías ya usadas en el repo (`requests`) y en la stdlib.
- El riesgo principal no es de licencia sino de **compatibilidad real por despliegue**: cada cliente puede exponer rutas, auth y payloads distintos.

## Configuración mínima REST
```json
{
  "base_url": "https://siesa.example.internal",
  "auth_mode": "basic",
  "username": "integracion",
  "password": "env:SIESA_PASSWORD",
  "primary_mode": "rest",
  "rest_base_path": "/api"
}
```

## Configuración mínima SOAP
```json
{
  "base_url": "https://siesa.example.internal",
  "auth_mode": "basic",
  "username": "integracion",
  "password": "env:SIESA_PASSWORD",
  "primary_mode": "soap",
  "soap_base_path": "/soap"
}
```

## Ejemplos

### REST por path explícito
```json
{
  "mode": "rest",
  "path": "/api/customers",
  "limit": 100,
  "pagination": {
    "strategy": "offset_limit"
  }
}
```

### REST por service/resource
```json
{
  "mode": "rest",
  "service": "sales",
  "resource": "orders",
  "limit": 50
}
```

### SOAP por operación
```json
{
  "mode": "soap",
  "path": "/soap/orders",
  "soap_action": "GetSalesOrders",
  "soap_operation": "GetSalesOrders",
  "soap_params": {
    "page": 1
  }
}
```

## Discovery
El conector no promete introspección mágica del modelo funcional de Siesa. Lo que sí hace:
- listar perfiles configurados
- inspeccionar endpoints REST definidos en `discover_rest_paths`
- leer un `wsdl_path` configurado y resumir servicios/operaciones

## Estado real de madurez
**implemented-v2-hardened** localmente.

Eso sí significa:
- código implementado
- manifest, docs y tests coherentes
- sin dependencias propietarias nuevas
- listo para validación con un endpoint real del cliente

Eso **no** significa todavía:
- `lab-tested`
- `field-tested`
- `production-ready`

## Pendiente exclusivamente por validación real
- endpoint Siesa o middleware real
- rutas reales
- autenticación real
- contratos de payload reales
- validación sobre datos reales
- smoke test con red/TLS del cliente

## Validación local
```bash
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.unit.test_siesa -v
PYTHONPATH=/root/trim-connectors python3 -m unittest tests.contract.test_registry_and_manifests tests.contract.test_docs_coverage -v
```

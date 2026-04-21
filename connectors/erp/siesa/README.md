# Siesa

## Resumen
Conector ERP para **Siesa** implementado de forma **honesta y configurable** sobre superficies **HTTP/REST** y **SOAP** que estén realmente expuestas en el despliegue del cliente.

## Decisión de alcance
No se encontró desde este entorno una documentación pública de developer portal/API de Siesa suficientemente estable y citable como para fijar endpoints oficiales del producto sin inventar.

Por eso, este conector:
- **sí** implementa un runtime fuerte y reutilizable para integraciones Siesa reales
- **no** finge conocer rutas oficiales universales de Siesa que pueden variar por versión, partner, vertical o middleware

## Qué soporta
- `connect`
- `test`
- `read`
- `discover`
- modo `rest`
- modo `soap`
- `basic`, `bearer`, `custom_header`, `none`
- perfiles reutilizables
- paginación `next_link` y `offset_limit`
- `dry_run`
- logging estructurado
- sanitización de secretos
- retries sobre errores transitorios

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

## Qué queda pendiente por entorno real
- endpoint real expuesto por Siesa o middleware del cliente
- credenciales reales
- esquema real de rutas, entidades y operaciones
- validación real de payloads y autorizaciones
- TLS/certificados y networking del entorno

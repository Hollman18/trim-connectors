# SAP Business One

## Resumen
Conector ERP para **SAP Business One** implementado localmente sobre **Service Layer** usando **Python + requests**.

## Investigación resumida

### Opción 1: Service Layer
La referencia pública de SAP Business One Service Layer describe una API REST/OData para entidades y acciones del sistema. Además, la propia documentación pública indica que en **SAP Business One FP 2405** el foco principal es **OData v4**.

### Opción 2: DI API
La documentación pública de la **DI API** muestra el modelo clásico basado en el objeto `Company` y el SDK de SAP Business One. Esa vía es válida en ciertos despliegues, pero menos coherente con este repo por dependencia operativa del stack clásico SAP B1.

## Decisión técnica
Se elige **Service Layer** como vía principal porque:
- encaja con el core Python compartido
- es más portable y testeable localmente
- permite mocks y pruebas unitarias sin SDK propietario local
- deja al repo en un estado más honesto y utilizable

## Runtime y librería
- Runtime: `python`
- Librería: `requests`

## Capacidades implementadas
- `connect`
- `test`
- `read`
- `discover`
- login a Service Layer
- reutilización de sesión por cookies
- perfiles reutilizables
- paginación OData por nextLink
- dry-run de requests
- logging estructurado
- retries en errores transitorios
- sanitización de secretos y cookies

## Configuración mínima
```json
{
  "base_url": "https://sapb1.example.internal:50000",
  "service_path": "/b1s/v2",
  "auth_mode": "service_layer_login",
  "company_db": "SBODEMOUS",
  "username": "manager",
  "password": "env:SAP_B1_PASSWORD"
}
```

## Qué probar en entorno real
- conectividad al puerto HTTPS real de Service Layer
- login con `CompanyDB` válido
- permisos de lectura sobre entidades reales
- disponibilidad de `BusinessPartners`, `Items`, `Orders` u otras entities necesarias
- certificados/TLS/reverse proxy reales

## Estado de madurez
**implemented-v2-hardened** localmente.

## Pendiente exclusivamente por entorno real
- SAP Business One Service Layer real
- credenciales reales
- autorización real
- dataset y entities reales del cliente

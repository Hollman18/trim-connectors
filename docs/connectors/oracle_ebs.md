# oracle_ebs

- Category: erp
- Runtime: python
- Auth: credentials
- Recommended library/SDK: requests
- License status: approved

## Purpose
Conector para **Oracle E-Business Suite** orientado a **Integrated SOA Gateway (ISG)** sobre HTTPS.

## Runtime decision
Se elige **Python** con **requests** porque es el runtime predominante del repo para conectores HTTP y permite cubrir REST + SOAP sin depender de SDKs propietarios ni de acceso a DB.

## Integration decision
### Primary path
**Oracle EBS ISG REST**

### Secondary/fallback path
**Oracle EBS ISG SOAP/WSDL**

## Why this is the realistic choice
- EBS expone integraciones empresariales normalmente vía **Integrated SOA Gateway**
- REST es la opción más natural para este repo y para pruebas locales
- SOAP sigue siendo relevante en despliegues EBS y por eso el conector también soporta ese transporte
- acceso directo a BD Oracle APPS no es una base razonable para un conector genérico de negocio en este repo

## Supported operations
- `connect`
- `test`
- `read`
- `discover`

## Discover model
El discover es deliberadamente honesto y conservador:
- perfiles configurados
- inspección de `discover_rest_paths`
- descarga/resumen de `wsdl_path`

## Semántica runtime-facing reforzada
- `response_mode=auto` ahora distingue JSON, XML y texto también en modo REST
- si un endpoint REST de ISG devuelve XML, el conector lo mapea a registros estructurados en vez de degradarlo a texto plano
- SOAP sigue detectando `Fault` explícitamente y exponiendo estructura XML utilizable para mapping downstream

No promete inventariar automáticamente todos los servicios EBS si no fueron publicados o si no hay permisos.

## Local maturity
**implemented-v2-hardened** a nivel local.

Eso significa:
- transporte HTTP implementado
- auth configurable
- SOAP y REST soportados
- parsing XML real tanto para SOAP como para respuestas REST XML
- retries y logging incluidos
- tests unitarios cubriendo casos clave

## Real-world dependencies still required
- instancia EBS accesible
- credenciales válidas
- permisos/grants reales
- endpoints ISG reales publicados

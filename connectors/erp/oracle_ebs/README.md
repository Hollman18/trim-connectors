# oracle_ebs

Conector Trim para **Oracle E-Business Suite (Oracle EBS)**.

## Decisión de integración
### Vía principal elegida
**Oracle E-Business Suite Integrated SOA Gateway (ISG) sobre HTTPS**, con prioridad en **REST** y soporte adicional **SOAP/WSDL**.

### Por qué esta vía
Es la opción más razonable para este repo porque:
- encaja con el patrón de conectores HTTP ya existente
- permite `connect`, `test`, `read` y `discover` locales con mocks reales de transporte
- evita depender de acceso directo a la base de datos de EBS, que sería más frágil y menos portable
- evita claims falsos sobre APIs PL/SQL internas no expuestas
- cubre la realidad de EBS: muchas integraciones modernas usan ISG REST, pero todavía hay despliegues SOAP muy comunes

### Qué **no** hace este conector
No pretende descubrir mágicamente toda la instalación EBS ni invocar paquetes internos sin que estén publicados en ISG. Si el servicio no existe, no está desplegado, o el usuario no tiene permiso, eso depende del entorno real.

## Runtime elegido
**Python + requests**

Motivos:
- ya es el estándar de este repo para conectores HTTP/ERP
- reduce dependencias externas
- suficiente para Basic Auth, Bearer, headers custom, REST y SOAP sobre HTTP
- fácil de testear localmente con mocks

## Capacidades implementadas
- `connect`
- `test`
- `read`
- `discover`
- modo principal configurable: `rest` o `soap`
- autenticación: `basic`, `bearer`, `custom_header`, `none`
- `profiles`
- `dry_run`
- retries para errores transitorios
- logging con redacción de secretos
- parsing JSON, texto, binario y XML SOAP
- paginación configurable (`none`, `next_link`, `offset_limit`)

## Configuración mínima REST
```json
{
  "base_url": "https://ebs.example.com",
  "auth_mode": "basic",
  "username": "env:ORACLE_EBS_USERNAME",
  "password": "env:ORACLE_EBS_PASSWORD",
  "primary_mode": "rest",
  "rest_base_path": "/webservices/rest"
}
```

## Configuración mínima SOAP
```json
{
  "base_url": "https://ebs.example.com",
  "auth_mode": "basic",
  "username": "env:ORACLE_EBS_USERNAME",
  "password": "env:ORACLE_EBS_PASSWORD",
  "primary_mode": "soap",
  "soap_base_path": "/webservices/SOAProvider/plsql"
}
```

## Ejemplos de uso
### REST por path explícito
```python
connector.read({
  "mode": "rest",
  "path": "/webservices/rest/xx_custom_api/orders",
  "method": "GET",
  "limit": 50,
  "pagination": {"strategy": "next_link"}
})
```

### REST por interfaz
```python
connector.read({
  "mode": "rest",
  "interface": "xx_custom_api/orders",
  "method": "GET"
})
```

### SOAP con parámetros estructurados
```python
connector.read({
  "mode": "soap",
  "path": "/webservices/SOAProvider/plsql/xx_order_service/",
  "soap_action": "getOrder",
  "soap_operation": "getOrder",
  "soap_params": {
    "orderNumber": "1001"
  }
})
```

### SOAP con envelope completo
```python
connector.read({
  "mode": "soap",
  "path": "/webservices/SOAProvider/plsql/xx_order_service/",
  "envelope": "<?xml version=\"1.0\"?><soapenv:Envelope xmlns:soapenv=\"http://schemas.xmlsoap.org/soap/envelope/\"><soapenv:Body>...</soapenv:Body></soapenv:Envelope>"
})
```

### Dry run
```python
connector.read({
  "mode": "rest",
  "path": "/webservices/rest/xx_custom_api/orders",
  "dry_run": true
})
```

## Cómo funciona `test()`
- si `test_mode=rest`, ejecuta un request HTTP configurable (`test_path`, `test_method`)
- si `test_mode=soap`, ejecuta un request SOAP configurable (`test_soap_action`, `test_soap_operation`, `test_soap_body`)

Por defecto no afirma que el servicio exista universalmente en todas las instalaciones EBS. Debes ajustar `test_path` al endpoint publicado en tu entorno.

## Cómo funciona `discover()`
`discover()` no inventa endpoints. Hace solo esto:
1. devuelve perfiles configurados
2. inspecciona paths listados en `discover_rest_paths`
3. opcionalmente descarga `wsdl_path` y resume conteos de `service`, `portType` y `operation`

Esto es intencional: en Oracle EBS real, los servicios disponibles dependen de qué interfaces fueron expuestas mediante ISG y qué grants/permisos existen.

## Limitaciones honestas
- no valida una instancia real Oracle EBS sin URL/credenciales/permisos reales
- no garantiza que `/webservices/rest` o un WSDL concreto existan en tu instalación
- no implementa acceso directo a tablas APPS ni PL/SQL interno vía DB
- no sustituye el trabajo de publicar/autorizar servicios en ISG
- el parsing SOAP es genérico; la semántica exacta del payload depende del WSDL real

## Qué queda para entorno real
Solo estas deudas quedan fuera del alcance local:
- instancia Oracle EBS real
- credenciales reales
- permisos reales
- endpoints/servicios/interfaces reales expuestos en ISG

Todo lo demás quedó implementado y testeable localmente.

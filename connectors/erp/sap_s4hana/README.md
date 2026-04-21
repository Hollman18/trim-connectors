# sap_s4hana

Conector Trim para SAP S/4HANA con dos transportes:

- **OData/HTTPS** (`transport=odata`) → ruta principal recomendada para trabajo local, clean-core y APIs públicas de SAP S/4HANA.
- **RFC/BAPI** (`transport=rfc`) → soporte opcional cuando el entorno dispone de `pyrfc` **y** del **SAP NetWeaver RFC SDK** propietario.

## Decisión de runtime

Se mantiene **Python**.

### Ruta principal elegida
**requests + OData/REST**.

Motivos:
- usable localmente sin SDK propietario
- alineado con enfoque clean-core y APIs públicas de S/4HANA
- fácil de probar con mocks
- menor fricción de despliegue que RFC

### Ruta secundaria soportada
**pyrfc + SAP NW RFC SDK** para casos on-prem/private cloud donde el landscape real expone RFC/BAPIs y el cliente ya tiene el SDK/licencia correspondiente.

## Capacidades
- connect
- test
- read
- discover
- dry-run seguro
- perfiles reutilizables (`profiles`)
- paginación OData por `@odata.nextLink` / `d.__next`
- auth `basic`, `bearer`, `oauth2_client_credentials`, `custom_header`, `none`
- logging con redacción de secretos
- retries sobre errores transitorios

## Ejemplo OData
```json
{
  "transport": "odata",
  "base_url": "https://my-s4.example.com",
  "service_path": "/sap/opu/odata/sap/API_BUSINESS_PARTNER",
  "auth_mode": "basic",
  "username": "TRIM_READER",
  "password": "env:S4_PASSWORD",
  "sap_client": "100",
  "profiles": {
    "business_partners": {
      "path": "A_BusinessPartner",
      "params": {
        "$top": 100
      }
    }
  }
}
```

### Read OData
```python
connector.read({
  "profile": "business_partners",
  "$select": "BusinessPartner,BusinessPartnerFullName",
  "$top": 10
})
```

## Ejemplo RFC
```json
{
  "transport": "rfc",
  "ashost": "sapapp.internal",
  "sysnr": "00",
  "client": "100",
  "user": "TRIM_RFC",
  "passwd": "env:SAP_PASSWD",
  "lang": "EN"
}
```

### Read RFC/BAPI
```python
connector.read({
  "function": "STFC_CONNECTION",
  "params": {
    "REQUTEXT": "hello"
  }
})
```

## Discover
- OData: intenta leer service document (`/`) y `$metadata`
- RFC: no hace scraping agresivo del sistema; devuelve `allowed_functions` y limitaciones operativas

## Limitaciones honestas
- sin landscape SAP real no se puede certificar conectividad real
- RFC depende de software propietario externo no redistribuible libremente con el repo
- los nombres exactos de servicios OData/BAPIs útiles dependen de la edición S/4HANA, activación y autorizaciones del cliente

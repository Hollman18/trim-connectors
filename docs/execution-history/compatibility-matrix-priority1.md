# Compatibility Matrix — Priority 1 Connectors

> Historical compatibility note for an early priority subset. Useful for background only; current connector-specific manifests and docs are more authoritative.

Matriz inicial de compatibilidad técnica recomendada para los 10 conectores prioritarios.

> Este documento es una guía operativa v1. No sustituye pruebas de laboratorio/campo.

| Connector | Python | Library | Estado de compatibilidad | Notas |
|---|---|---|---|---|
| modbus_tcp | 3.10+ | pymodbus | probable | validar API exacta usada por versión 3.x |
| opcua | 3.10+ | asyncua | probable | revisar licencia y compatibilidad de browse/read en entornos reales |
| mqtt | 3.10+ | paho-mqtt | alta | muy extendido, falta prueba real de broker/SSL |
| siemens_s7 | 3.10+ | python-snap7 | media | depende de SO/arquitectura y acceso a PLC Siemens |
| ethernet_ip | 3.10 preferido; 3.11+ con riesgo | pycomm3 | guardada | fuerte para Allen-Bradley Logix, pero pycomm3 no tiene desarrollo activo ni drop-in replacement claro; falta validar PLC/firmware/runtime |
| sap_s4hana | 3.10+ | pyrfc | media | bloqueado por SDK SAP propietario si no está instalado |
| salesforce | 3.10+ | simple-salesforce | media-alta | requiere confirmar licencia y versión de APIs |
| microsoft_dynamics_365_crm | 3.10+ | msal + requests | alta | requiere validar tenant/scopes/resource URL |
| postgresql | 3.10+ | psycopg | alta técnica / revisión legal | base ya migrada a psycopg; falta cierre legal formal |
| rest_api | 3.10+ | requests | alta | base genérica y muy madura |

## Compatibilidad por entorno

## Linux
- todos son teóricamente viables
- `python-snap7` y `pyrfc` requieren más validación práctica por binarios/SDK

## Docker / contenedores
- `requests`, `msal`, `simple-salesforce`, `paho-mqtt`, `pymodbus`, `pycomm3` suelen ser más directos
- `pyrfc` y algunos drivers industriales requieren empaquetado especial

## Red OT / IT
- OT: Modbus, OPC-UA, S7, EtherNet/IP dependen de reachability y firewalls industriales
- IT/Cloud: Salesforce, Dynamics, REST, SAP RFC dependen de credenciales, VPN o whitelisting

## Recomendación operativa

### Conectores lighthouse más seguros para profundizar primero
1. `modbus_tcp`
2. `mqtt`
3. `ethernet_ip`
4. `postgresql`
5. `rest_api`
6. `microsoft_dynamics_365_crm`

### Conectores con review especial antes de endurecer
1. `opcua` por licencia (`asyncua`)
2. `sap_s4hana` por SDK propietario
3. `salesforce` por licencia no clara en metadato PyPI
4. `postgresql` por confirmar licencia final oficial de `psycopg` y endurecer operación real

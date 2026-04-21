# License Audit — Priority 1 Connectors

> Historical license audit snapshot for an earlier subset of the catalog. Keep as background context only; do not treat it as complete or current license closure for the full repo.

Auditoría inicial de licencias y compatibilidad para los 10 conectores prioritarios de `trim-connectors`.

> Estado: investigación local avanzada basada en metadatos oficiales de PyPI y revisión técnica del stack propuesto. Sigue pendiente la comprobación final uno a uno contra repos oficiales/archivos LICENSE y dependencias transitivas, pero ya permite decisiones iniciales de arquitectura y riesgo.

## Política objetivo del repositorio
Preferir librerías con licencia:
- MIT
- Apache-2.0
- BSD

Evitar adopción final sin revisión cuando aparezcan:
- GPL
- LGPL
- licencias duales ambiguas
- SDKs propietarios o con redistribución restringida

---

## Matriz resumida

| Connector | Library | PyPI version observada | Licencia reportada | Compatibilidad con política | Observación |
|---|---|---:|---|---|---|
| modbus_tcp | pymodbus | 3.13.0 | BSD-3-Clause | Aprobable | buena candidata |
| opcua | asyncua | 1.1.8 | LGPLv3+ | Riesgo / revisar | choca con la regla de evitar GPL/LGPL |
| mqtt | paho-mqtt | 2.1.0 | EPL-2.0 OR BSD-3-Clause | Revisar | preferir uso bajo BSD-3-Clause si aplica claramente |
| siemens_s7 | python-snap7 | 3.0.0 | MIT | Aprobable | buena candidata |
| ethernet_ip | pycomm3 | 1.2.16 | MIT | Aprobable | buena candidata |
| sap_s4hana | pyrfc | 3.3.1 | Apache-2.0 | Aprobable con caveat | depende además del SAP NW RFC SDK propietario |
| salesforce | simple-salesforce | 1.12.9 | None en PyPI | Revisar | falta confirmar LICENSE en repo oficial |
| microsoft_dynamics_365_crm | msal | 1.36.0 | MIT | Aprobable | buena candidata |
| postgresql | psycopg | 3.3.3 | None en PyPI | Revisar | requiere confirmación final en repo oficial/LICENSE |
| rest_api | requests | 2.33.1 | Apache-2.0 | Aprobable | buena candidata |

---

## Evaluación por conector

## 1. modbus_tcp — `pymodbus`
- versión observada: `3.13.0`
- licencia reportada: `BSD-3-Clause`
- estado: **aprobable**
- compatibilidad Python: normalmente moderna y activa; validar versión mínima exacta en `pyproject` del paquete
- recomendación: mantener como opción principal para Modbus TCP/RTU

## 2. opcua — `asyncua`
- versión observada: `1.1.8`
- licencia reportada: `GNU Lesser General Public License v3 or later`
- estado: **riesgo / revisar**
- problema: la política pedida indica no usar GPL; LGPL también debe revisarse con legal/comercial
- recomendación: no cerrar adopción final sin review legal; evaluar alternativas o aislar este conector si se mantiene

## 3. mqtt — `paho-mqtt`
- versión observada: `2.1.0`
- licencia reportada: `EPL-2.0 OR BSD-3-Clause`
- estado: **revisar pero viable**
- observación: al ser dual, podría ser aceptable bajo BSD-3-Clause, pero debe verificarse en el repo oficial y su texto LICENSE
- recomendación: marcar como candidato fuerte sujeto a confirmación documental

## 4. siemens_s7 — `python-snap7`
- versión observada: `3.0.0`
- licencia reportada: `MIT`
- estado: **aprobable**
- caveat técnico: requiere probar compatibilidad por arquitectura/OS y acceso real a PLC Siemens
- recomendación: mantener como principal

## 5. ethernet_ip — `pycomm3`
- versión observada: `1.2.16`
- licencia reportada: `MIT`
- estado: **aprobable**
- caveat técnico: validar series específicas y permisos/tags en entornos reales Allen-Bradley
- recomendación: mantener como principal

## 6. sap_s4hana — `pyrfc`
- versión observada: `3.3.1`
- licencia reportada: `Apache-2.0`
- estado: **aprobable con caveat fuerte**
- problema real: aunque `pyrfc` sea aceptable, el conector depende del SAP NetWeaver RFC SDK, que es propietario y con restricciones de distribución
- recomendación: aprobar librería Python pero marcar el conector como dependiente de SDK propietario externo

## 7. salesforce — `simple-salesforce`
- versión observada: `1.12.9`
- licencia reportada en PyPI: `None`
- estado: **revisar**
- problema: falta confirmar licencia real en el repo oficial / archivo LICENSE
- recomendación: no declararlo aprobado hasta verificar repositorio oficial

## 8. microsoft_dynamics_365_crm — `msal` (+ `requests`)
- versión observada: `1.36.0`
- licencia reportada: `MIT`
- estado: **aprobable**
- caveat técnico: validar versión API de Dynamics, scopes `.default` y endpoints OData concretos
- recomendación: mantener como principal

## 9. postgresql — `psycopg`
- versión observada: `3.3.3`
- licencia reportada en PyPI: `None`
- estado: **revisar**
- problema: el metadato PyPI no deja la licencia explícita; requiere verificación final en repo oficial/LICENSE
- avance: ya se cambió la base del repo para trabajar sobre `psycopg` en vez de `psycopg2-binary`
- recomendación: mantener `psycopg` como dirección técnica, pero no marcar `approved` hasta confirmar formalmente la licencia y compatibilidad operativa

## 10. rest_api — `requests`
- versión observada: `2.33.1`
- licencia reportada: `Apache-2.0`
- estado: **aprobable**
- recomendación: mantener como estándar HTTP base

---

## Compatibilidad inicial recomendada

Esta es una recomendación operativa inicial del repo, no una certificación final:

| Connector | Library | Recommended action |
|---|---|---|
| modbus_tcp | pymodbus | keep |
| opcua | asyncua | hold for legal review |
| mqtt | paho-mqtt | keep after dual-license confirmation |
| siemens_s7 | python-snap7 | keep |
| ethernet_ip | pycomm3 | keep |
| sap_s4hana | pyrfc | keep with proprietary-SDK warning |
| salesforce | simple-salesforce | verify repo/license first |
| microsoft_dynamics_365_crm | msal + requests | keep |
| postgresql | psycopg2-binary | replace/evaluate psycopg v3 |
| rest_api | requests | keep |

---

## Decisión operativa actual

### Aprobados para seguir profundizando
- `pymodbus`
- `python-snap7`
- `pycomm3`
- `msal`
- `requests`
- `pyrfc` solo si se acepta explícitamente la dependencia del SDK SAP propietario

### En revisión obligatoria antes de endurecer más
- `asyncua`
- `paho-mqtt` (confirmar ruta de licencia dual)
- `simple-salesforce`
- `psycopg`

## Riesgos abiertos
1. faltan dependencias transitivas y sus licencias
2. faltan repos oficiales verificados uno a uno
3. faltan rangos exactos de compatibilidad por Python y OS
4. faltan pruebas reales de red/sistema por conector
5. `asyncua` no encaja limpiamente con la política pedida y `psycopg` aún requiere confirmación formal de licencia en su fuente oficial
6. `pyrfc` requiere SDK propietario fuera de PyPI

---

## Próximos pasos recomendados
1. revisar repos oficiales y archivo LICENSE por cada librería crítica
2. fijar versiones recomendadas y máximas probadas
3. reemplazar librerías de riesgo si hace falta
4. documentar compatibilidad Python/OS/vendor por conector
5. crear score `approved | review | blocked` dentro del registry
6. evaluar migración de `psycopg2-binary` a `psycopg` v3 si mejora alineación legal/técnica

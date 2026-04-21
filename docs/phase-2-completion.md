# Phase 2 Completion

> Historical phase record. Kept for traceability. The repo has moved far beyond this phase; use current governance/readiness docs for present-state decisions.

Fase 2: Riesgo legal y dependencias.

## Objetivos de la fase
- mejorar la decisión legal/técnica de las librerías críticas
- formalizar política de licencias
- actualizar manifests de Priority 1 con estados más claros
- convertir esta fase en base de decisión, no en opinión informal

## Resultado
### Hecho
- revisión reforzada de metadatos oficiales PyPI para Priority 1
- política de licencias creada en `docs/license-policy.md`
- auditoría de licencias actualizada
- matriz de compatibilidad actualizada
- manifests de Priority 1 alineados con decisiones de riesgo actuales

## Decisiones operativas clave
- `modbus_tcp`: approved
- `opcua`: review
- `mqtt`: review hasta confirmar la ruta dual-license
- `siemens_s7`: approved
- `ethernet_ip`: approved
- `sap_s4hana`: approved-with-caveat por SDK SAP propietario
- `salesforce`: review
- `microsoft_dynamics_365_crm`: approved
- `postgresql`: migrar y trabajar con `psycopg`, aún en review hasta confirmar licencia final oficial y operación real
- `rest_api`: approved

## Qué no pertenece todavía a esta fase
- validación legal definitiva por counsel
- revisión de dependencias transitivas completa
- pruebas reales de campo
- promoción a production-ready

# trim-connectors

Repositorio de conectores industriales y empresariales para conectar sistemas de fábrica, plataformas OT, middleware e infraestructura enterprise con Trim, OpenClaw y futuros runtimes de integración.

## Estado actual real

`trim-connectors` ya no es un scaffold temprano.
Hoy es una base fuerte de **connector catalog + connector fabric + runtime local ejecutable + remote-ready local posture** con:
- `core/` común reutilizable
- registry central
- contrato JSON compartido
- validación de manifests
- cobertura docs/manifests
- suite unitaria/contract/runtime creciente
- **73 conectores implementados localmente** en distintos dominios
- runtime local real endurecido por múltiples olas
- postura edge/remote-local ya aterrizada y fortalecida por olas remotas dedicadas
- readiness/preflight/deployment/operability mucho más maduras que al inicio

## Qué puede afirmarse honestamente hoy

El repo está:
- **muy fuerte a nivel local**
- **muy fuerte como preparación remota local**
- **muy maduro como baseline técnico local**
- **muy cerca de “solo falta validación real”**
- **todavía pendiente de cierre Git/freeze final**

Eso significa:
- código local serio
- manifests/doc coverage funcionando
- tests útiles y ya bastante amplios
- runtime local real con surface HTTP útil
- readiness/preflight ya ejecutables localmente
- edge/remote-local model ya operativo
- deployment/install posture mucho más aterrizada
- remote bootstrap/host-readiness/lifecycle/config/troubleshooting/packaging ya modelados y validados localmente
- deuda restante cada vez más concentrada en:
  - endpoints reales
  - PLCs/gateways/IEDs reales
  - tenants reales
  - credenciales reales
  - permisos reales
  - host/runtime real
  - lab/campo real
  - validación remota real
  - cierre Git/freeze final

## Qué NO puede afirmarse todavía

El catálogo completo **no** debe presentarse aún como:
- universalmente `production-ready`
- validado masivamente en campo
- garantizado para cualquier deployment real
- plataforma runtime totalmente validada en despliegues reales
- modo remoto probado fuerte en infraestructura real

Mientras no exista evidencia real suficiente, los estados superiores (`lab-tested`, `field-tested`, `production-ready`) deben seguir tratándose con disciplina.

## Qué es el repo

`trim-connectors` es una base de plataforma de conectores con:
- contrato JSON común
- `core/` compartido
- catálogo gobernado por manifests
- estrategia Python-first con soporte futuro para runtimes nativos cuando un conector realmente lo justifique
- scripts comunes para test, validación y cobertura documental
- preparación explícita para:
  - runtime mínimo real
  - validación real por familias
  - integración futura con módulo de conectores en Trim
  - acceso gobernado desde agentes
  - ejecución local y edge/remote-local

## Qué problema resuelve

Permite que Trim/OpenClaw y futuros componentes de plataforma hablen con múltiples sistemas industriales y empresariales sin depender de una implementación distinta por proyecto.

Casos típicos:
- PLCs y protocolos OT
- SCADA e historiadores
- MES
- ERP
- CMMS / EAM
- CRM
- bases de datos
- middleware / integraciones
- IoT y edge
- mensajería/event streaming
- energía, metering y trazabilidad
- exports e interfaces enterprise específicas por cliente

## Mapa del repo

```text
trim-connectors/
├── core/               # base connector, schema, auth, retry, registry, logging
├── connectors/         # conectores por categoría
├── manifests/          # metadata de catálogo por conector
├── docs/               # arquitectura, madurez, readiness, docs por conector
├── requirements/       # dependencias agrupadas por familia
├── scripts/            # validación, schema, testing, scaffolding, preflight helpers
├── runtime/            # runtime local activo: config, services, storage, api
├── native/             # reservado para conectores no-Python
├── examples/           # ejemplos no secretos de conexiones, requests y evidencia
└── tests/              # unit + contract + runtime
```

## Cobertura actual resumida

### ERP / business
- `sap_s4hana`
- `sap_business_one`
- `oracle_netsuite`
- `sap_hana`
- `oracle_ebs`
- `workday`
- `microsoft_dynamics_365_fo`
- `odoo`
- `siesa`
- `zeus_salud`

### CRM / service / CMMS
- `microsoft_dynamics_365_crm`
- `salesforce`
- `servicenow`
- `ibm_maximo`

### MES / manufacturing operations
- `mes_critical_manufacturing`
- `siemens_opcenter`
- `sepasoft_mes`
- `aveva_mes`

### Databases / data platforms
- `postgresql`
- `snowflake`
- `influxdb`
- `redis`
- `mssql`
- `mysql_mariadb`
- `oracle_database`

### Cloud / integrations / events
- `rest_api`
- `google_pubsub`
- `azure_iot_hub`
- `aws_iot_core`
- `node_red_api`
- `unified_namespace`
- `apache_kafka`
- `rabbitmq`
- `sftp`
- `lims_rest`

### Historians / industrial data
- `osisoft_pi`
- `osi_pi_af`
- `ge_proficy_historian`
- `rockwell_factorytalk`
- `aveva_historian`
- `ignition_tag_historian`
- `canary_historian`

### OT / PLC / field
- `modbus_tcp`
- `modbus_rtu`
- `mqtt`
- `mqtt_sparkplug_b`
- `opcua`
- `opcua_ha`
- `ethernet_ip`
- `siemens_s7`
- `omron_fins`
- `beckhoff_ads`
- `mitsubishi_melsec`
- `canbus_canopen`
- `dnp3`
- `iec104`
- `iec61850`
- `dlms_cosem`
- `bacnet`
- `profinet`
- `profibus_gateway`

### SCADA / DCS / industrial platforms
- `ignition`
- `kepware_opc_server`
- `siemens_wincc`
- `aveva_intouch`
- `aveva_system_platform`
- `emerson_deltav`
- `abb_800xa`
- `honeywell_experion`
- `schneider_ecostruxure`
- `factorytalk_linx`

### IoT / vision / traceability
- `cognex_vision`
- `zebra_api`

## Total actual
- **73 conectores** implementados localmente en el catálogo actual

## Runtime maturity after final local waves

El repo ya incluye una base de runtime local real endurecida a través de:
- runtime maturity waves `R1`–`R8`
- final local waves `CF1`–`CF4`
- olas finales 1–5 de hardening, edge, readiness, operabilidad y deployment

### Fortalezas locales actuales del runtime
- surface HTTP local ejecutable
- auth/authz base con policy enforcement
- persistencia de runs/evidence/state
- lifecycle base de conexiones
- conceptos edge/remote-local ejecutables
- rutas readiness/preflight
- diagnostics bundle
- operability summary
- deployment profiles
- post-install checks
- deployment summary
- run timeline

## Remote readiness after OLA REMOTA 1–8

El modo remoto/edge ya fue reforzado específicamente a través de:
- **OLA REMOTA 1** — bootstrap remoto fuerte
- **OLA REMOTA 2** — host readiness remoto serio
- **OLA REMOTA 3** — lifecycle remoto completo del nodo
- **OLA REMOTA 4** — config / secrets posture remota
- **OLA REMOTA 5** — operación y troubleshooting remoto
- **OLA REMOTA 6** — simulación remota más fuerte
- **OLA REMOTA 7** — packaging remoto fuerte
- **OLA REMOTA 8** — auditoría remota dedicada

### Fortalezas actuales del modo remoto
- bootstrap remoto con `prepare()` / `verify()`
- scripts de preparación/verificación edge
- host readiness remoto con clasificación útil
- lifecycle remoto con estados y timestamps clave
- payloads de config remota y posture de secretos
- diagnostics y troubleshooting remotos
- simulación negativa más fuerte
- packaging remoto con runbook, checklist y summary
- auditoría remota dedicada

### Estado honesto del remoto
El modo remoto está hoy:
- **muy fuerte como preparación remota local**
- **bien modelado, bien documentado y bastante bien tensionado localmente**
- **todavía pendiente de validación remota real**

Eso significa que aún faltan para cerrar el remoto de verdad:
- hosts remotos reales
- redes reales
- firewalls/TLS/proxy reales
- despliegue real en edge nodes
- heartbeat/registration reales
- evidencia de troubleshooting y operación remota en campo

## Qué quedó especialmente fuerte después del hardening reciente

### 1. Compliance de implementados
- `REMAINING_IMPLEMENTED_REVIEW = 0`
- ningún implementado quedó en `license_status=review`
- los implementados están en:
  - `approved`
  - o `approved-with-caveat`

### 2. Dependencias / instalación / readiness
El repo ahora distingue mucho mejor:
- packaging reality
- drivers/client runtimes
- host readiness
- family installability
- first-run readiness
- deployment profiles
- post-install posture
- remote packaging posture

### 3. Robustez y validación por familias
El repo ahora documenta y empieza a ejecutar localmente:
- robustez por familias
- readiness por familias
- olas de validación
- evidence/promotion rules
- blocking conditions
- secuenciación de validación real

### 4. Preparación de plataforma
El repo ya contiene modelos fuertes para:
- observabilidad de plataforma
- runtime mínimo real
- límites de operación (`test`, `discover`, `read`, `sync`, `preflight`)
- policy / approval boundary
- result mapping
- edge identity / heartbeat / registration
- diagnostics y support-oriented summaries
- remote diagnostics/troubleshooting
- remote packaging/install guidance

## Etapas cerradas actualmente

Las siguientes etapas y olas internas quedaron cerradas formalmente y auditadas fuertemente a nivel local:
- Etapas 1–5 históricas del repo
- Runtime Lots 1–8 implementados localmente
- Runtime maturity `R1`–`R8`
- `CF1`–`CF4`
- OLA FINAL 1 — Runtime Local Hardening Total
- OLA FINAL 2 — Runtime Remoto / Edge Ejecutable Localmente
- OLA FINAL 3 — Preflight / Readiness / Validation Runner Total
- OLA FINAL 4 — API / Operability / Observability Closure
- OLA FINAL 5 — Packaging / Deployment / Remote Install Closure
- OLA REMOTA 1–8 de refuerzo remoto local

## Qué sigue de verdad

El siguiente gran faltante ya no es tanto técnico-local.
Lo que falta principalmente es:

1. **cierre Git/freeze final del repo**
2. **auditoría global final post-cleanup**
3. **primeras olas reales de validación**
4. **guardar evidencia real de runs/promociones**
5. **validar conectores en entornos reales**
6. **validar el modo remoto en hosts/redes reales**

En otras palabras:

### ya no falta tanto framework local
### faltan cierre Git final + validación real local y remota

## Principios del repo
1. **Contrato común primero**
2. **Python por defecto**
3. **Políglota solo cuando realmente convenga**
4. **Nada de crashes crudos**
5. **Gobernanza por catálogo**
6. **Honestidad técnica**
7. **No fingir field validation**
8. **No confundir hardening local con production-readiness**

## Estados de madurez
Estados formales documentados en `docs/governance/maturity-levels.md`.

Los más usados hoy:
- `implemented-v2`
- `implemented-v2-hardened`
- `implemented-locally`
- `implemented-locally-hardened`
- `lab-tested`
- `field-tested`
- `production-ready`

## Cómo validar rápido
```bash
cd /root/trim-connectors
PYTHONPATH=/root/trim-connectors python3 scripts/validate_manifests.py
PYTHONPATH=/root/trim-connectors python3 scripts/check_docs_coverage.py
PYTHONPATH=/root/trim-connectors python3 -m unittest discover -s tests -v
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector modbus_tcp --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/validate_schema.py --connector modbus_tcp
```

## Documentación clave

### Base del repo
- arquitectura general → `docs/architecture/architecture-overview.md`
- estrategia de lenguaje → `docs/language-strategy.md`
- estándar de manifests → `docs/governance/connector-manifest-standard.md`
- niveles de madurez → `docs/governance/maturity-levels.md`
- readiness de claims → `docs/governance/production-claims-readiness.md`
- guía de validación real → `docs/validation/real-world-validation-guide.md`
- testing → `docs/testing.md`

### Readiness / despliegue / validación
- readiness real / priorización → `docs/validation/readiness-for-real-environments.md`
- checklists operativos → `docs/validation/checklists/`
- family installation matrix → `docs/catalogs/family-installation-matrix.md`
- host readiness → `docs/catalogs/host-readiness-matrix.md`
- validation wave sequencing → `docs/validation/validation-wave-sequencing.md`
- evidence promotion rules → `docs/validation/evidence-promotion-rules.md`
- deployment runtime profiles → `docs/runtime/deployment-runtime-profiles.md`
- post-install checks → `docs/runtime/post-install-checks.md`
- runbook mínimo → `docs/runtime/operational-runbook-minimum.md`
- edge install runbook → `docs/runtime/edge-install-runbook.md`
- edge host checklist → `docs/runtime/edge-host-checklist.md`

### Plataforma / runtime
- platform architecture → `docs/architecture/platform-architecture.md`
- runtime minimum platform → `docs/runtime/runtime-minimum-platform.md`
- runtime local active note → `runtime/README.md`
- edge/runtime local posture → `docs/runtime/final-local-maturity-note.md`
- runtime component map → `docs/runtime/runtime-component-map.md`
- runtime execution flow → `docs/runtime/runtime-execution-flow.md`
- runtime result mapping → `docs/runtime/runtime-result-mapping.md`
- remote readiness audit → `docs/runtime/remote-readiness-audit.md`
- remote gap summary → `docs/runtime/remote-gap-summary.md`

### Cierre / baseline / auditoría
- índice docs → `docs/README.md`
- freeze candidate status → `docs/execution-history/freeze-candidate-status.md`
- final repo closure plan → `docs/execution-history/final-repo-closure-plan.md`
- pre-close audit note → `docs/execution-history/pre-close-audit-note.md`
- canonical docs state → `docs/decisions/canonical-docs-state.md`
- catalog runtime-facing baseline → `docs/catalogs/catalog-runtime-facing-baseline.md`

## Regla de honestidad
El valor actual del repo es:
- arquitectura seria
- base común reusable
- catálogo amplio
- múltiples conectores endurecidos localmente
- compliance y readiness mucho más limpios
- runtime local real
- edge/remote-local posture
- readiness/deployment/operability visibles y ejecutables localmente
- remote-ready local posture mucho más fuerte
- preparación real para runtime mínimo y fase lab/campo

## Frontera honesta restante
La incertidumbre principal ya está concentrada en:
- endpoints reales
- credenciales reales
- drivers/SDKs/libraries reales en hosts objetivo
- despliegues OT/ERP/MES/SCADA reales
- hosts/remotos reales
- redes/firewalls/TLS reales
- lab/pilot/field evidence
- cierre Git/freeze final del repositorio

## Nuevas bases estructurales
- índice docs → `docs/README.md`
- runtime activo → `runtime/README.md`
- ejemplos → `examples/README.md`
- scripts canónicos → `scripts/README.md`

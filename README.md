# trim-connectors

Repositorio de conectores industriales y empresariales para conectar sistemas de fábrica, plataformas OT, middleware e infraestructura enterprise con Trim, OpenClaw y futuros runtimes de integración.

## Estado actual real

`trim-connectors` ya no es un scaffold temprano.
Hoy es una base fuerte de **connector catalog + connector fabric groundwork** con:
- `core/` común reutilizable
- registry central
- contrato JSON compartido
- validación de manifests
- cobertura docs/manifests
- suite unitaria/contract creciente
- **73 conectores implementados localmente** en distintos dominios
- múltiples etapas cerradas con auditoría local y cierre honesto de madurez

## Qué puede afirmarse honestamente hoy

El repo está:
- **muy fuerte a nivel local**
- **bien endurecido a nivel documental-operativo**
- **listo para pasar a runtime real + validación real**

Eso significa:
- código local serio
- manifests/doc coverage funcionando
- tests útiles
- hardening razonable en muchos conectores
- compliance de implementados muy limpiado
- dependencia/instalación/readiness mucho más aterrizadas que al inicio
- deuda restante cada vez más concentrada en:
  - endpoints reales
  - PLCs/gateways/IEDs reales
  - tenants reales
  - credenciales reales
  - permisos reales
  - host/runtime real
  - lab/campo real

## Qué NO puede afirmarse todavía

El catálogo completo **no** debe presentarse aún como:
- universalmente `production-ready`
- validado masivamente en campo
- garantizado para cualquier deployment real
- plataforma runtime plenamente implementada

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
├── scripts/            # validación, schema, testing, scaffolding
├── native/             # reservado para conectores no-Python
└── tests/              # unit + contract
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

### 3. Robustez y validación por familias
El repo ahora documenta:
- robustez por familias
- olas de validación
- evidence/promotion rules
- blocking conditions
- secuenciación de validación real

### 4. Preparación de plataforma
El repo ya contiene modelos fuertes para:
- observabilidad de plataforma
- runtime mínimo
- límites de operación (`test`, `discover`, `read`, `sync`, `preflight`)
- policy / approval boundary
- result mapping

## Etapas cerradas actualmente

Las siguientes etapas del roadmap interno quedaron cerradas formalmente y auditadas fuertemente:

1. **Etapa 1 — Compliance y realidad de dependencias**
2. **Etapa 2 — Installation and Runtime Readiness**
3. **Etapa 3 — Platform Observability**
4. **Etapa 4 — Runtime Minimum Implementation**
5. **Etapa 5 — Real Validation Execution**

## Qué sigue de verdad

El siguiente gran salto ya no es tanto documental.
Lo que falta principalmente es:

1. **implementar el runtime mínimo real**
2. **ejecutar preflights/readiness reales**
3. **correr primeras olas reales de validación**
4. **guardar evidencia real de runs/promociones**
5. **validar conectores en entornos reales**

En otras palabras:

### ya no falta tanto framework
### falta runtime real + validación real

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
Estados formales documentados en `docs/maturity-levels.md`.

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
- arquitectura general → `docs/architecture.md`
- estrategia de lenguaje → `docs/language-strategy.md`
- estándar de manifests → `docs/connector-manifest-standard.md`
- niveles de madurez → `docs/maturity-levels.md`
- readiness de claims → `docs/production-claims-readiness.md`
- guía de validación real → `docs/real-world-validation-guide.md`
- testing → `docs/testing.md`

### Readiness / despliegue / validación
- readiness real / priorización → `docs/readiness-for-real-environments.md`
- checklists operativos → `docs/checklists/`
- family installation matrix → `docs/family-installation-matrix.md`
- host readiness → `docs/host-readiness-matrix.md`
- validation wave sequencing → `docs/validation-wave-sequencing.md`
- evidence promotion rules → `docs/evidence-promotion-rules.md`

### Plataforma / runtime
- platform architecture → `docs/platform-architecture.md`
- runtime minimum platform → `docs/runtime-minimum-platform.md`
- operation modes → `docs/operation-modes.md`
- local runtime → `docs/local-runtime.md`
- edge runtime → `docs/edge-runtime.md`
- runtime component map → `docs/runtime-component-map.md`
- runtime execution flow → `docs/runtime-execution-flow.md`
- runtime result mapping → `docs/runtime-result-mapping.md`
- observability envelope → `docs/observability-envelope-model.md`

## Regla de honestidad
El valor actual del repo es:
- arquitectura seria
- base común reusable
- catálogo amplio
- múltiples conectores endurecidos localmente
- compliance y readiness mucho más limpios
- preparación real para runtime mínimo y fase lab/campo

Lo que sigue ahora no es solo codificar más; es **implementar el runtime mínimo real y validar en entornos reales con disciplina**.

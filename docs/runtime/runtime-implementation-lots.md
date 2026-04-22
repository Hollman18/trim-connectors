# Runtime Implementation Lots

## Purpose

Split runtime implementation work into realistic lots for agent execution.

## Lot 1 — Enterprise/API first wave
Target:
- `rest_api`
- `salesforce`
- `servicenow`
- `workday`
- `oracle_netsuite`
- `oracle_ebs`
- `odoo`
- `siesa`
- `zeus_salud`

Reason:
- high leverage
- lower runtime ambiguity
- good first candidates for near-complete runtime execution

## Lot 2 — Messaging and integration wave
Target:
- `rabbitmq`
- `sftp`
- `google_pubsub`
- `mqtt`
- `mqtt_sparkplug_b`
- `unified_namespace`
- `apache_kafka`

Reason:
- strong cross-customer value
- bounded execution models
- good fit for runtime pipeline hardening

## Lot 3 — Database wave
Target:
- `postgresql`
- `mysql_mariadb`
- `mssql`
- `oracle_database`
- `sap_hana`
- `snowflake`
- `redis`
- `influxdb`

Reason:
- strong leverage
- good runtime/read/test patterns
- caveat handling can be standardized

## Lot 4 — Historian and SCADA web/API wave
Target:
- `osisoft_pi`
- `osi_pi_af`
- `rockwell_factorytalk`
- `canary_historian`
- `ge_proficy_historian`
- `ignition_tag_historian`
- `node_red_api`
- `ignition`

Reason:
- similar evidence/read/discover patterns
- useful after API/database lots

## Lot 5 — OPC / platform wave
Target:
- `opcua`
- `opcua_ha`
- `kepware_opc_server`
- `siemens_wincc`
- `factorytalk_linx`
- `abb_800xa`
- `aveva_intouch`
- `aveva_system_platform`
- `emerson_deltav`
- `honeywell_experion`
- `schneider_ecostruxure`

Reason:
- common runtime/observability/discovery patterns
- stronger deployment caveats than Lot 1/2/3

## Lot 6 — ERP/MES special wave
Target:
- `sap_business_one`
- `sap_s4hana`
- `microsoft_dynamics_365_fo`
- `microsoft_dynamics_365_crm`
- `mes_critical_manufacturing`
- `aveva_mes`
- `sepasoft_mes`
- `siemens_opcenter`
- `ibm_maximo`

Reason:
- strong business value
- still deployment-specific enough to deserve a focused wave

## Lot 7 — OT direct wave
Target:
- `modbus_tcp`
- `modbus_rtu`
- `siemens_s7`
- `beckhoff_ads`
- `mitsubishi_melsec`
- `omron_fins`
- `ethernet_ip`

Reason:
- direct OT runtime patterns
- stronger field/runtime dependence
- should be hardened after earlier waves

## Lot 8 — OT specialized wave
Target:
- `bacnet`
- `canbus_canopen`
- `dlms_cosem`
- `dnp3`
- `iec104`
- `iec61850`
- `profinet`
- `profibus_gateway`
- `cognex_vision`
- `zebra_api`

Reason:
- stronger hardware/topology/runtime sensitivity
- highest need for cautious claims

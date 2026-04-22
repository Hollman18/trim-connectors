# Runtime Implementation Matrix

## Purpose

Classify implemented connectors by runtime-implementation viability so work can be executed in realistic lots.

## Classification

### R1 — Can be pushed near "only real validation pending"
Characteristics:
- strong local implementation base
- low/medium packaging ambiguity
- runtime shape can be implemented strongly without needing field hardware first

### R2 — Can be strengthened heavily, but real environment/runtime caveats remain stronger
Characteristics:
- runtime can be made strong
- host/client/driver/auth/runtime specifics still matter materially

### R3 — Runtime can improve, but real field/hardware/gateway conditions remain dominant
Characteristics:
- runtime work still helps
- but field topology/hardware/runtime specifics will continue to limit how far local implementation alone can go

## Matrix

### R1
- `rest_api`
- `salesforce`
- `servicenow`
- `workday`
- `oracle_netsuite`
- `oracle_ebs`
- `odoo`
- `siesa`
- `zeus_salud`
- `rabbitmq`
- `sftp`
- `google_pubsub`
- `mqtt`
- `mqtt_sparkplug_b`
- `unified_namespace`
- `postgresql`
- `mysql_mariadb`
- `redis`
- `influxdb`
- `lims_rest`
- `ibm_maximo`
- `aveva_mes`
- `sepasoft_mes`
- `siemens_opcenter`
- `canary_historian`
- `ge_proficy_historian`
- `ignition_tag_historian`

### R2
- `mssql`
- `oracle_database`
- `sap_hana`
- `snowflake`
- `aveva_historian`
- `osisoft_pi`
- `osi_pi_af`
- `rockwell_factorytalk`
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
- `sap_business_one`
- `sap_s4hana`
- `microsoft_dynamics_365_fo`
- `microsoft_dynamics_365_crm`
- `aws_iot_core`
- `azure_iot_hub`
- `node_red_api`
- `ignition`
- `cognex_vision`
- `zebra_api`
- `mes_critical_manufacturing`

### R3
- `modbus_tcp`
- `modbus_rtu`
- `siemens_s7`
- `beckhoff_ads`
- `mitsubishi_melsec`
- `omron_fins`
- `ethernet_ip`
- `bacnet`
- `canbus_canopen`
- `dlms_cosem`
- `dnp3`
- `iec104`
- `iec61850`
- `profinet`
- `profibus_gateway`
- `apache_kafka`

## Rule

R1 should usually be the first target for runtime-implementation agents.
R2 should follow with stronger host/runtime caveat handling.
R3 should be approached with narrower claims and stronger honesty around field dependence.

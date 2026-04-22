# Family Installation Matrix

## Purpose

Provide a deployment-oriented installation matrix by connector family so future integrators can understand host assumptions before attempting lab, local, or edge execution.

## Interpretation

### Packaging classes
- `A` = mostly pure Python / relatively low-friction
- `B` = Python plus host driver/runtime assumptions
- `C` = native/binding/SDK-sensitive or infrastructure-sensitive

### Host readiness levels
- `baseline` = normal Python host is often sufficient
- `prepared-host` = Python host plus documented drivers/runtime/system packages
- `specialized-host` = host requires family-specific runtime prep or OT/utility-specific packaging discipline

## Matrix

| Family | Typical connectors | Packaging class | Host readiness | Key install reality |
|---|---|---:|---|---|
| REST / SaaS / enterprise APIs | `rest_api`, `salesforce`, `servicenow`, `workday`, `oracle_netsuite`, `oracle_ebs`, `ibm_maximo`, `aveva_mes`, `sepasoft_mes`, `siemens_opcenter` | A | baseline | Python packages are usually straightforward; auth, scopes, TLS, and tenant config dominate real deployment complexity |
| Messaging / integration middleware | `rabbitmq`, `sftp`, `google_pubsub`, `mqtt`, `mqtt_sparkplug_b`, `unified_namespace` | A-B | baseline to prepared-host | Usually installable with Python packages only; real broker/server access, TLS, and credentials matter most |
| Kafka / stream client runtimes | `apache_kafka` | B | prepared-host | Python package is straightforward, but runtime expectations around librdkafka and enterprise broker config must be explicit |
| Open relational DBs | `postgresql`, `mysql_mariadb` | A-B | baseline to prepared-host | Python driver packaging is usually manageable; TLS, auth plugins, proxies and server policies still matter |
| Driver/client-backed DBs | `mssql`, `oracle_database`, `sap_hana`, `snowflake`, `aveva_historian` | B | prepared-host | Driver/client/runtime availability is a first-class deployment concern |
| OPC-style industrial | `opcua`, `opcua_ha`, `kepware_opc_server`, `siemens_wincc`, `factorytalk_linx`, `abb_800xa`, `aveva_system_platform`, `aveva_intouch`, `schneider_ecostruxure`, `emerson_deltav`, `honeywell_experion` | A-B | prepared-host | Python package install may be easy, but endpoint security, certificates, namespaces, and plant reachability make deployment-dependent reality explicit |
| Historian web/API families | `osisoft_pi`, `osi_pi_af`, `rockwell_factorytalk`, `canary_historian`, `ge_proficy_historian`, `ignition_tag_historian` | A-B | prepared-host | Requests-based packaging is often easy, but auth mode, PI/Windows integrated auth, endpoint publication and deployment topology matter |
| PLC direct TCP families | `modbus_tcp`, `siemens_s7`, `beckhoff_ads`, `mitsubishi_melsec`, `omron_fins` | B-C | prepared-host to specialized-host | Runtime may be installable, but real deployment depends strongly on protocol stack/runtime support and plant connectivity |
| Serial / gateway / field OT | `modbus_rtu`, `bacnet`, `canbus_canopen`, `profibus_gateway`, `profinet` | B-C | specialized-host | Serial adapters, gateway assumptions, network shape, broadcast/routing behavior, and field interfaces matter materially |
| Utility / protection / specialist OT | `dnp3`, `iec104`, `iec61850`, `dlms_cosem` | C | specialized-host | Binding/runtime packaging plus utility/IED/meter topology and security specifics make this the most deployment-sensitive class |

## Rule

Family installability should be discussed at the family level first, then narrowed to connector-specific caveats where necessary.

# Top 50 Priority Connectors

> Historical planning document. Useful as archived prioritization context, but it does **not** describe the current active state of the repo anymore. Prefer the main `README.md`, connector manifests, and readiness docs for current-state decisions.

Lista oficial de conectores prioritarios para `trim-connectors`, pensada para maximizar valor real en:
- Colombia
- LatAm
- mercado global industrial razonable

## Objetivo
No perseguir el catálogo más grande primero, sino el conjunto de conectores con mayor impacto práctico para integrar datos de fábrica de punta a punta:
- OT / PLC / protocolos
- SCADA / historiadores
- MES / producción
- ERP
- mantenimiento
- CRM / servicio
- bases de datos
- integración / IoT

## Criterios de selección
1. adopción industrial real
2. relevancia en manufactura Colombia/LatAm
3. relevancia global suficiente
4. capacidad de exponer datos útiles para un Factory Brain
5. factibilidad técnica de integración
6. reutilización del patrón de implementación

---

# Top 50 oficial

## OLA 1 — Universal / mayor reutilización técnica
Estos 10 conectores dan la mejor base transversal para empezar a construir profundidad real.

1. **modbus_tcp**
2. **opcua**
3. **mqtt**
4. **siemens_s7**
5. **ethernet_ip**
6. **postgresql**
7. **mssql**
8. **rest_api**
9. **ignition**
10. **kepware_opc_server**

### Por qué esta ola es la primera
- cubre planta + middleware + datos empresariales simples
- representa los patrones técnicos más reutilizables
- tiene alto valor real para conectividad base
- permite derivar muchos otros conectores después

---

## OLA 2 — Enterprise central / negocio industrial
11. **sap_s4hana**
12. **sap_business_one**
13. **microsoft_dynamics_365_fo**
14. **salesforce**
15. **ibm_maximo**
16. **sap_pm**
17. **odoo**
18. **infor_eam**
19. **oracle_netsuite**
20. **hubspot**

### Por qué esta ola es la segunda
- conecta mantenimiento, ERP, inventarios, órdenes y clientes
- abre el camino para visión end-to-end negocio ↔ planta
- tiene muy alta presencia en organizaciones medianas y grandes

---

## OLA 3 — Supervisión, historian y smart manufacturing
21. **siemens_wincc**
22. **aveva_intouch**
23. **osisoft_pi**
24. **rockwell_factorytalk_view**
25. **influxdb**
26. **node_red_api**
27. **machinemetrics**
28. **tulip**
29. **sap_digital_manufacturing**
30. **aveva_mes**

### Por qué esta ola es la tercera
- refuerza visibilidad operativa
- abre historian/SCADA/MES
- permite integrar smart manufacturing y plataformas modernas de planta

---

## OLA 4 — Protocolos y vendors adicionales de alto valor
31. **modbus_rtu**
32. **mqtt_sparkplug_b**
33. **profinet**
34. **omron_fins**
35. **mitsubishi_melsec**
36. **bacnet**
37. **io_link**
38. **ge_proficy_historian**
39. **mysql_mariadb**
40. **mongodb**

### Por qué esta ola es la cuarta
- cubre diversidad real de máquinas, OEMs y building/utilities
- amplía mucho la cobertura industrial sin perder foco
- mejora la presencia regional y global del catálogo

---

## OLA 5 — Expansión de ecosistema y edge/cloud industrial
41. **apache_kafka**
42. **azure_iot_hub**
43. **thingsboard**
44. **oracle_fusion_erp**
45. **epicor_kinetic**
46. **infor_cloudsuite_industrial**
47. **fiix**
48. **maintainx**
49. **siemens_opcenter**
50. **abb_ac500**

### Por qué esta ola es la quinta
- cierra huecos de edge, cloud y enterprise adicional
- fortalece mantenimiento SaaS y ecosistema extendido
- da mayor cobertura a proyectos complejos o multinacionales

---

# Resumen por familia

## OT / PLC / protocolos / edge
- modbus_tcp
- opcua
- mqtt
- siemens_s7
- ethernet_ip
- modbus_rtu
- mqtt_sparkplug_b
- profinet
- omron_fins
- mitsubishi_melsec
- bacnet
- io_link
- abb_ac500

## SCADA / historian / supervisión
- ignition
- kepware_opc_server
- siemens_wincc
- aveva_intouch
- osisoft_pi
- rockwell_factorytalk_view
- ge_proficy_historian
- node_red_api

## MES / producción / smart manufacturing
- machinemetrics
- tulip
- sap_digital_manufacturing
- aveva_mes
- siemens_opcenter

## ERP
- sap_s4hana
- sap_business_one
- microsoft_dynamics_365_fo
- odoo
- oracle_netsuite
- oracle_fusion_erp
- epicor_kinetic
- infor_cloudsuite_industrial

## Mantenimiento / EAM / CMMS
- ibm_maximo
- sap_pm
- infor_eam
- fiix
- maintainx

## CRM / servicio
- salesforce
- hubspot

## Databases / integración general
- postgresql
- mssql
- rest_api
- influxdb
- mysql_mariadb
- mongodb
- apache_kafka

## IoT / cloud / edge platform
- azure_iot_hub
- thingsboard

---

# Estándar de profundidad por conector

Cada conector del Top 50 debe completarse con este checklist mínimo antes de considerarlo serio:

1. decisión final de runtime
2. librería/SDK principal elegido con justificación
3. licencia revisada
4. compatibilidad por versión/Python/OS
5. `config.json` mínimo y avanzado
6. `connect()` robusto
7. `test()` robusto
8. `read()` útil de verdad
9. `discover()` útil
10. retries/errores/logging coherentes con `core/`
11. manifest detallado
12. documentación exhaustiva
13. smoke tests mínimos
14. riesgos/limitaciones documentados
15. estado de madurez real

---

# Reglas de trabajo para este Top 50

## Regla 1 — No profundizar al azar
Se trabaja por olas y por orden interno de prioridad.

## Regla 2 — Un conector a la vez
No avanzar 10 conectores a medias. Terminar uno de forma seria antes de pasar al siguiente.

## Regla 3 — No promover por intuición
`lab-tested`, `field-tested` y `production-ready` requieren evidencia.

## Regla 4 — No sacrificar gobernanza por velocidad
Todo avance debe dejar actualizado:
- manifest
- docs
- tests mínimos
- estado del conector

---

# Siguiente paso recomendado

Empezar por el primer conector de la OLA 1:
1. **modbus_tcp**
2. **opcua**
3. **mqtt**
4. **siemens_s7**
5. **ethernet_ip**

Orden sugerido de ejecución inicial:
- `modbus_tcp`
- `rest_api`
- `postgresql`
- `mqtt`
- `ethernet_ip`

Porque ofrecen la mejor combinación de:
- valor real
- bajo bloqueo legal
- alta reutilización técnica
- facilidad relativa para endurecerlos pronto

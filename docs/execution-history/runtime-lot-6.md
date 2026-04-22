# Runtime Lot 6 Status

## Scope
ERP/MES special wave:
- `sap_business_one`
- `sap_s4hana`
- `microsoft_dynamics_365_fo`
- `microsoft_dynamics_365_crm`
- `mes_critical_manufacturing`
- `aveva_mes`
- `sepasoft_mes`
- `siemens_opcenter`
- `ibm_maximo`

## Goal
Push this lot toward stronger runtime-facing implementation so that only real validation remains where honestly possible.

## Work mode
- bounded subgroups
- shared runtime patterns
- honest maturity discipline
- no fake field validation

## 2026-04-21 runtime hardening snapshot for SAP/Dynamics subgroup
Completed in this pass:
- `sap_business_one`: added optional `connect_preflight` and preserved last connect failure for more truthful `test()` behavior
- `sap_s4hana`: added optional `connect_preflight` for both OData and RFC paths plus preserved last connect failure for `test()`
- `microsoft_dynamics_365_fo`: added runtime `profiles`, optional `connect_preflight`, stronger read metadata/tracing, and discover exposure of configured profiles
- `microsoft_dynamics_365_crm`: added runtime `profiles`, optional `connect_preflight`, stronger read metadata/tracing, and discover exposure of configured profiles

Remaining honest blockers for this subgroup:
- real tenant / landscape connectivity
- real credentials and application registrations
- live authorization and entity availability
- any environment-specific API quirks only observable against customer systems

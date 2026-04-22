# Runtime Lot 5 Status

## Scope
OPC / platform wave:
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

## Goal
Push this lot toward stronger runtime-facing implementation so that only real validation remains where honestly possible.

## Work mode
- bounded subgroups
- shared runtime patterns
- honest maturity discipline
- no fake field validation

## Current subgroup note: SCADA / OPC wrappers
Latest hardening pass covered:
- `siemens_wincc`
- `factorytalk_linx`
- `schneider_ecostruxure`

What was strengthened:
- advisory connect preflight / runtime traces
- richer `test()` metadata
- read/discover metadata friendlier for runtime mapping and operator diagnosis
- tighter config/docs/tests/manifest alignment

Remaining honest gap for this subgroup: real endpoint validation, real credentials/certificates, and real namespace/tag confirmation in field environments.

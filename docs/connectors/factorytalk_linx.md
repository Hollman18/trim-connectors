# factorytalk_linx

- Category: scada
- Status: implemented-v2-hardened
- Runtime: python
- Auth: credentials
- Recommended library: asyncua
- Covered family: FactoryTalk Linx / FactoryTalk Linx Gateway via northbound OPC UA exposure

## Summary
This connector remains intentionally scoped to **FactoryTalk Linx via OPC UA**. In this runtime-hardening pass the main improvements were operational semantics and traceability rather than changing scope.

## Strengthened runtime-facing layer
- advisory `preflight_on_connect`
- richer `test()` metadata with scope/preflight context
- `read()` metadata enriched for mapping/runtime traces
- `discover()` carries both coverage notes and preflight context
- config/manifest/tests updated accordingly

## Out of scope
- proprietary Linx admin/config APIs
- FactoryTalk View native surfaces
- OPC DA/DCOM
- writes/commands

## Remaining real dependency
Only live validation remains: reachable OPC UA endpoint, real credentials, real tags/namespaces, and certificate/trust reality.

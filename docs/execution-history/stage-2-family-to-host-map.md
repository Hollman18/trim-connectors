# Stage 2 Family to Host Map

## Purpose

Map connector families to their most realistic execution-host expectations.

## Mapping

| Family | Primary host profile | Secondary host profile | Why |
|---|---|---|---|
| REST / SaaS / enterprise APIs | H1 | H2 | usually software-standard execution, auth/config dominate |
| Messaging / middleware | H1 | H2 | generally software-standard, but broker/runtime/TLS details may justify stronger prep |
| Open relational DBs | H1 | H2 | often executable from standard hosts if network and auth are available |
| Driver/client-backed DBs | H2 | H1 | driver/client/runtime assumptions make prepared hosts preferable |
| OPC-style industrial | H3 | H2 | network placement and endpoint security matter more than pure packaging |
| Historian web/API families | H2 | H3 | integrated auth/publication topology often require prepared or plant-adjacent hosts |
| PLC direct TCP families | H3 | H4 | network placement and device access matter strongly |
| Serial / gateway / field OT | H4 | H3 | field adapters/gateways and hardware/runtime assumptions dominate |
| Utility / protection / specialist OT | H4 | H3 | specialized bindings, topology and security make field-oriented hosts most realistic |

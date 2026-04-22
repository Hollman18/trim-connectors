# Host Readiness Matrix

## Purpose

Operationalize Stage 2 host expectations so future integrators can reason about whether a real execution host is actually suitable for a family before attempting installation or first-run validation.

## Host readiness states

### HR0 — Not ready
The host is missing required runtime, reachability, or environmental assumptions.

### HR1 — Baseline ready
The host can support low-friction families under bounded validation conditions.

### HR2 — Prepared ready
The host has explicit runtime/driver/security preparation required for deployment-sensitive families.

### HR3 — Specialized ready
The host is suitable for field/edge/specialized OT families with stronger runtime, topology, or hardware assumptions.

## Family-to-readiness expectation

| Family | Minimum host readiness | Typical blockers |
|---|---|---|
| REST / SaaS / enterprise APIs | HR1 | outbound network, auth/scopes, missing Python packages |
| Messaging / middleware | HR1-HR2 | TLS material, broker reachability, runtime package gaps |
| Open relational DBs | HR1-HR2 | TLS/auth/plugin mismatch, missing DB driver package, network |
| Driver/client-backed DBs | HR2 | missing ODBC/client/runtime, TLS/wallet config, driver mismatch |
| OPC-style industrial | HR2-HR3 | endpoint reachability, certificate/trust gaps, plant network placement |
| Historian web/API families | HR2 | auth/publication path mismatch, integrated auth/runtime assumptions |
| PLC direct TCP families | HR2-HR3 | protocol runtime gaps, route/addressing mismatch, plant network placement |
| Serial / gateway / field OT | HR3 | missing adapters/gateways/line settings/runtime support |
| Utility / protection / specialist OT | HR3 | missing bindings/native runtime, topology/security model mismatch |

## Rule

Family execution should not begin on a host below its minimum readiness state.
A host may match the correct profile family (`H1`/`H2`/`H3`/`H4`) and still remain blocked if its actual readiness state is below the minimum required `HR` level for that family.

# Family Robustness Scorecard

## Purpose

Make family robustness visible in a compact, execution-friendly format so future integrators and reviewers do not treat the full connector catalog as uniformly robust.

## Interpretation

### Tier A — Strong local foundation / higher rollout confidence
Typical characteristics:
- strong local implementation pattern
- lower packaging ambiguity
- easier bounded smoke tests
- high validation leverage across customers

### Tier B — Strong local foundation / deployment-dependent
Typical characteristics:
- strong local implementation exists
- real deployment variability is material
- auth/topology/runtime differences matter significantly
- still good candidates, but rollout confidence should stay conditional

### Tier C — Honest but field-sensitive / infrastructure-sensitive
Typical characteristics:
- stronger dependency on hardware, drivers, gateways, bindings, or field topology
- deployment conditions dominate uncertainty
- should be approached with more caution and narrower claims before field evidence

## Scorecard

| Family | Tier | Why |
|---|---|---|
| REST / SaaS / enterprise APIs | A | usually strong packaging reality, repeatable auth patterns, high validation leverage |
| Messaging / middleware | A | bounded use cases and generally manageable runtime assumptions |
| Open relational DBs | A | strong local patterns and good leverage, though env/TLS still matter |
| Driver/client-backed DBs | B | strong connectors, but real deployment depends on drivers/client runtimes |
| OPC-style industrial | B | asyncua-based patterns are strong locally, but plant network/security/certificate realities matter materially |
| Historian web/API families | B | requests-based approach is strong, but integrated auth/publication topology often varies |
| PLC direct TCP families | B | locally solid but more deployment-sensitive than API/DB families |
| Serial / gateway / field OT | C | runtime, gateway, adapter, and topology details materially affect repeatability |
| Utility / protection / specialist OT | C | native bindings, field maps, and utility/IED conditions dominate uncertainty |

## Rule

Tier classification is a deployment-confidence aid, not a maturity-state replacement.
A Tier A family may still have connectors below `field-tested`, and a Tier C family may still be locally excellent.

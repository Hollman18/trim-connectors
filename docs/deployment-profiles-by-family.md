# Deployment Profiles by Family

## Purpose

Define which deployment profile is usually most realistic for each connector family.

## Deployment profiles

### Profile L1 — Standard local/lab host
Good fit when packaging is mostly Python and the target system is reachable from a normal validation host.

### Profile L2 — Prepared integration host
Requires driver/runtime prep, explicit TLS/auth setup, or stronger host assumptions.

### Profile E1 — Plant-adjacent host
Requires network proximity to plant systems but not necessarily specialized field hardware.

### Profile E2 — Specialized edge/field host
Requires serial adapters, utility bindings, native OT runtime prep, or very deployment-specific connectivity.

## Family mapping

| Family | Recommended profile |
|---|---|
| REST / SaaS / enterprise APIs | L1 |
| Messaging / middleware | L1-L2 |
| Open relational DBs | L1-L2 |
| Driver/client-backed DBs | L2 |
| OPC-style industrial | E1 or prepared L2 depending on reachability |
| Historian web/API | L2 or E1 depending on auth/network topology |
| PLC direct TCP | E1 |
| Serial / gateway / field OT | E2 |
| Utility / protection / specialist OT | E2 |

## Rule

A deployment profile is not a maturity claim.
It is a realistic host-preparation expectation.

# Family Validation Scorecard

## Purpose

Translate family-based validation planning into an execution-friendly scorecard.

## Priority buckets

### V1 — Validate first
Families with high business value, high reuse, and comparatively manageable validation setup.

### V2 — Validate next
Families with strong value but more environment-specific complexity.

### V3 — Validate later / targeted
Families where field conditions, bindings, specialized hardware, or topology dominate uncertainty.

## Scorecard

| Family | Priority | Why |
|---|---|---|
| REST / SaaS / enterprise APIs | V1 | high business value, high reuse, generally easier bounded validation |
| Messaging / middleware | V1 | bounded smoke tests and strong cross-customer leverage |
| Open relational DBs | V1 | repeatable validation patterns and strong leverage |
| Driver/client-backed DBs | V1-V2 | high value, but driver/runtime preparation matters |
| OPC-style industrial | V2 | strategically important but more deployment-dependent |
| Historian web/API families | V2 | strong value but auth/publication/topology vary materially |
| PLC direct TCP families | V2 | strong OT value, but network/access details matter more |
| Serial / gateway / field OT | V3 | physical/runtime/gateway conditions dominate validation effort |
| Utility / protection / specialist OT | V3 | high field sensitivity and specialized runtime/topology needs |

## Rule

Validation priority is not a maturity label.
It is an execution-order recommendation.

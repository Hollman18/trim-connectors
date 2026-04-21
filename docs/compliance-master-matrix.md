# Compliance Master Matrix

## Purpose

Provide a repo-level consolidated compliance view that goes beyond per-manifest posture and makes family-level and repo-level treatment explicit.

## Interpretation

### License posture
- `approved`
- `approved-with-caveat`
- `review`
- `blocked`

### Packaging / redistribution posture
- `redistributable-likely`
- `redistributable-with-caveat`
- `host-installed-external-runtime`
- `environment-specific-review`

## Implemented families summary

| Family | Typical posture | Packaging / redistribution posture | Notes |
|---|---|---|---|
| REST / SaaS / enterprise APIs | mostly `approved` | `redistributable-likely` | packaging is usually straightforward; deployment caveats are more operational than license-driven |
| Messaging / middleware | mostly `approved`, some `approved-with-caveat` | `redistributable-likely` to `redistributable-with-caveat` | Kafka-style client/runtime assumptions deserve stronger caveat language |
| Open relational DBs | mostly `approved` | `redistributable-likely` to `redistributable-with-caveat` | DB drivers are generally manageable, but deployment/runtime specifics still matter |
| Driver/client-backed DBs | mostly `approved-with-caveat` | `host-installed-external-runtime` or `redistributable-with-caveat` | ODBC/client/runtime assumptions are first-class concerns |
| OPC-style industrial | mostly `approved` | `redistributable-likely` to `redistributable-with-caveat` | deployment caveats are dominated more by plant reality than by license posture |
| Historian web/API families | mixed `approved` / `approved-with-caveat` | `redistributable-likely` to `environment-specific-review` | integrated auth and publication topology may affect packaging expectations |
| PLC direct TCP families | mostly `approved` | `redistributable-with-caveat` | runtime and deployment conditions matter more than base package licensing |
| Serial / gateway / field OT | often `approved-with-caveat` | `redistributable-with-caveat` to `environment-specific-review` | hardware/runtime/gateway dependence should remain explicit |
| Utility / protection / specialist OT | often `approved-with-caveat` | `host-installed-external-runtime` or `environment-specific-review` | bindings/native stacks and field topology justify stronger caution |

## Repo-level truth

### Implemented connectors
Implemented connectors now have explicit compliance posture and no implemented connector remains in generic `review` status.

### Skeleton / research connectors
Skeleton and research connectors may still remain in `review` because their runtime/library choice, redistribution posture, or legal/deployment treatment is not yet mature enough for normalization.

## Rule

A repo may still contain `review` entries overall while still being able to say:
- implemented connectors have been compliance-normalized
- unresolved compliance remains concentrated in skeleton/research or future connectors

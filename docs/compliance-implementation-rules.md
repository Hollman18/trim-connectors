# Compliance Implementation Rules

## Purpose

Make compliance posture operational instead of purely descriptive.

## Rule 1 — Implemented connectors may not remain in generic review without a specific reason
If a connector is implemented and still in `review`, the repo should treat that as normalization debt.

## Rule 2 — `approved-with-caveat` must explain the caveat
The manifest notes should state why the connector is not treated as frictionless packaging or straightforward deployment.

## Rule 3 — `approved-with-caveat` is not a packaging green light
It means the connector is acceptable to keep and advance, but deployment/runtime/redistribution conditions still matter materially.

## Rule 4 — `production-ready` should not ignore packaging posture
A connector with unresolved host-runtime or redistribution assumptions must not be promoted casually.

## Rule 5 — skeleton/research may remain in review legitimately
The repo should not force fake closure where the connector is not mature enough yet.

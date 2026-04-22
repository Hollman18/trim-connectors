# Stage 1 Workstreams

## Purpose

Break Stage 1 into concrete workstreams that can be executed and audited.

## Workstream A — Compliance / license closure

### Goal
Reduce ambiguity around dependency licensing, SDK caveats, redistribution limits, and promotion guardrails.

### Expected outputs
- dependency compliance matrix
- priority-family compliance review notes
- stronger manifest/license notes where caveats apply
- reduced high-value `license_status=review`

### Key questions
- what is the primary dependency/license for each priority family?
- is redistribution straightforward, caveated, or blocked?
- does the connector rely on vendor SDK terms outside normal OSS assumptions?

## Workstream B — Dependency and runtime reality

### Goal
Document the actual technical prerequisites needed for repeated deployment.

### Expected outputs
- dependency class model by family
- family requirement notes
- pure-Python vs driver-backed vs SDK-backed classification
- runtime sensitivity notes

### Key questions
- what breaks if the host is missing drivers or native libs?
- what is importable vs what is operationally usable?
- what differs between local dev, lab host, and edge host?

## Workstream C — Installation and preflight hardening

### Goal
Reduce install-time surprises and improve readiness checks.

### Expected outputs
- preflight checklist model
- install prerequisite checklist by family
- local/lab/edge installation expectation notes
- runtime/OS assumption visibility

### Key questions
- what should be checked before first validation attempt?
- what are the minimum host assumptions by family?
- what is acceptable to defer versus what must be known up front?

## Workstream D — Family robustness signaling

### Goal
Make family-level robustness more visible and actionable.

### Expected outputs
- Tier A / B / C robustness classification
- family-level interpretation guidance
- stronger linkage to validation priority

### Key questions
- which families deserve early confidence?
- which are deployment-dependent but still strong?
- which are structurally more fragile without field evidence?

## Workstream E — Stage 1 audit readiness

### Goal
Prepare the stage for formal review and audit.

### Expected outputs
- clearer closure evidence
- stronger linkage between readiness docs
- cleaner sequencing into Stage 2

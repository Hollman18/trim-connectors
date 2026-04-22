# Stage 2 — Installation and Runtime Readiness

## Purpose

Launch the second execution stage focused on turning Stage 1 realism into stronger operational readiness for installation, host preparation, runtime execution, and first real validation attempts.

Stage 1 clarified reality.
Stage 2 should make that reality more executable.

## Why this stage exists

After Stage 1, the repo is much clearer about:
- compliance posture
- packaging caveats
- dependency reality
- robustness by family
- validation planning by family

But clarity alone is not enough.
Real deployment still requires stronger operational readiness for:
- actual host preparation
- repeatable installability
- family-specific runtime assumptions
- realistic first-run/preflight execution
- transition from documentation to operational checkability

## Stage objective

Move the repo from "well-classified and realistic" toward "operationally ready for prepared installation and first execution attempts".

## Scope

This stage covers:
1. operational host-readiness framing
2. installability and runtime-readiness preparation by family
3. executable preflight direction
4. stronger deployment-profile discipline
5. readiness for first real validation attempts

## Out of scope

This stage does not yet require:
- broad field validation execution
- final runtime platform service implementation
- final control plane implementation
- final Trim/OpenClaw integration execution

## Main questions this stage must answer

1. What should a real execution host look like for each family?
2. Which assumptions belong to local/lab hosts versus plant-adjacent or specialized hosts?
3. What preflight checks should eventually become executable rather than only descriptive?
4. What should an integrator verify before attempting the first real run of a connector family?
5. How can the repo reduce installation surprises further without pretending universal packaging simplicity?

## Success condition

Stage 2 is successful when installation/runtime readiness becomes operational enough that a future integrator can use the repo as a realistic preparation guide for first real execution attempts.

At the current mature end-state of Stage 2, this should mean the repo already contains host-readiness framing, preflight output logic, first-run readiness criteria, and gate-style checks rather than only high-level classification.

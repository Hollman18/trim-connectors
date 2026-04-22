# Stage 1 — Compliance and Dependency Reality

## Purpose

Launch the first execution stage focused on reducing the gap between strong local implementation and realistic deployment readiness.

This stage is about making the repo more honest, more deployable, and less ambiguous regarding compliance, packaging constraints, drivers, SDKs, and runtime prerequisites.

## Why this stage comes first

In real deployments, projects often fail before connector logic is the problem.
They fail because of:
- unclear license/compliance posture
- missing SDKs/drivers
- hidden ODBC/native requirements
- unsupported OS/runtime assumptions
- installability surprises

Therefore, Stage 1 must harden reality before broader operational rollout work continues.

## Scope

This stage covers:
1. compliance / license closure planning
2. dependency / driver / SDK / native-runtime visibility
3. family-based deployment reality classification
4. installability / packaging preconditions
5. stronger documentation for real prerequisite awareness

## Out of scope

This stage does not yet require:
- real field validation itself
- complete runtime-platform implementation
- final control plane implementation
- final Trim/OpenClaw integration

## Main objectives

### Objective 1 — Reduce compliance ambiguity
Turn vague compliance debt into an explicit tracked closure plan.

### Objective 2 — Make dependency reality visible
Clarify which connectors are:
- pure Python / low-friction
- driver-backed
- SDK-backed
- native/runtime-sensitive
- deployment-dependent

### Objective 3 — Improve deployment predictability
Make it easier for a future integrator to know what is required before trying to run connectors in local, lab, or edge contexts.

### Objective 4 — Protect maturity honesty
Ensure connectors are not over-interpreted as equally deployable just because they are all implemented locally.

## Required outputs

This stage should produce, strengthen, or operationalize:
- compliance/license hardening plan
- dependency/install hardening plan
- family robustness classification
- dependency family matrices
- preflight/install expectation model
- clearer connector-family caveat language where required

## Required questions this stage must answer

1. Which high-value connectors still have unresolved license/compliance posture?
2. Which connectors require external drivers, SDKs, ODBC, or native libraries?
3. Which connector families are easiest to deploy repeatedly?
4. Which families are locally strong but deployment-dependent?
5. Which families are structurally fragile before lab/field validation?
6. What must an integrator verify before attempting real validation?

At the current end-state of Stage 1 for implemented connectors, unresolved generic compliance review has been reduced to zero; remaining `review` status should now be interpreted as backlog/skeleton maturity rather than implemented-catalog ambiguity.

## Success condition

Stage 1 is successful when the repo becomes materially more realistic about what it takes to deploy and validate connectors outside the local dev sandbox.

## Closing criteria

This stage should not be closed until:
- compliance debt is classified more explicitly for priority families
- dependency/install reality is clearer by family
- visible robustness tiers are documented
- preflight/install expectations are clearly documented
- the repo is better prepared for realistic rollout planning

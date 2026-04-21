# Runtime Operation Boundaries

## Purpose

Define the minimum runtime treatment expected by operation kind.

## `preflight`
- should stop before meaningful target-system execution
- may inspect readiness assumptions
- should return readiness-oriented output

## `test`
- should perform a minimal bounded connectivity/health check
- should avoid broad or mutating behavior

## `discover`
- should remain bounded and not imply unbounded crawler semantics
- should produce discovery-oriented evidence

## `read`
- should remain within connector-safe read scope
- should produce operation summary plus read evidence

## `sync`
- should be treated as a job-oriented boundary, not merely a larger inline read
- should produce async/job-style evidence and status interpretation

## Rule

The runtime should not collapse all operation kinds into the same execution semantics.

A minimal implementation may sequence operation kinds gradually, but it should preserve the conceptual difference between them from the start.

# Final Repo Closure Plan

## Purpose
Consolidate the current dirty worktree into a final local baseline so the repository can honestly move from "very strong locally" to "locally frozen and awaiting real validation".

## Current worktree categories
### 1. Git sanitation
- tracked `__pycache__` / `.pyc` removals still visible
- `.gitignore` and index cleanup not yet fully closed as a final baseline commit

### 2. Runtime and examples
- new `runtime/` structure now materially exists
- new `tests/runtime/` suites exist
- new deployment/readiness/operability services exist
- `examples/` and runtime-supporting files remain part of the final structure

### 3. Docs consolidation
- canonical docs now live under structured areas
- historical docs are still mixed with moved/deleted/stubbed legacy paths in the worktree
- runtime maturity and freeze notes were added late and must be included in final consolidation

### 4. Catalog/runtime-facing changes
- connector docs/manifests/configs/connectors/tests were modified across many families during runtime-lot and final-wave hardening
- these need to remain grouped as catalog/runtime-facing closure, not mixed into pure repo sanitation

## Recommended final closure blocks
### Block A — Git sanitation
- finalize `.gitignore`
- keep removal of tracked caches
- ensure `runtime_data/` remains ignored/local-only

### Block B — Docs structure consolidation
- consolidate canonical docs and moved historical stubs
- include runtime maturity/freeze notes
- keep execution-history artifacts explicitly historical

### Block C — Scripts and operational helpers
- include `scripts/preflight/` and wrapper consistency
- include deployment/install helper additions

### Block D — Runtime / examples / runtime tests
- include `runtime/`
- include `tests/runtime/`
- include `examples/`
- include runtime HTTP/edge/readiness/operability/deployment maturity

### Block E — Catalog / runtime-facing connector changes
- manifests
- registry alignment
- connector docs
- connector code/config adjustments
- family/unit tests linked to runtime-facing hardening

## Honest closure statement to reach
After these blocks are consolidated and revalidated, the repo should be describable as:
- locally very mature
- runtime-backed
- readiness/deployment-oriented
- frozen as a local baseline
- with remaining uncertainty concentrated in real validation only

## Required validation after closure
- full relevant test suite green
- `MANIFESTS_OK`
- `DOCS_COVERAGE_OK`
- final global audit after cleanup

# Runtime Agent Execution Plan

## Purpose

Define how agent-driven runtime implementation work should proceed.

## Execution principle

Do not send agents against the full catalog at once.
Use bounded lots with coherent families and similar runtime patterns.

## Recommended order

1. Lot 1 — Enterprise/API first wave
2. Lot 2 — Messaging and integration wave
3. Lot 3 — Database wave
4. Lot 4 — Historian and SCADA web/API wave
5. Lot 5 — OPC / platform wave
6. Lot 6 — ERP/MES special wave
7. Lot 7 — OT direct wave
8. Lot 8 — OT specialized wave

## Agent brief baseline
Each agent lot should:
- review current connector implementations
- identify missing runtime-facing pieces
- implement runtime-facing hardening where realistically possible
- strengthen docs/tests/manifests if needed
- keep maturity honesty
- leave only real validation pending when that is actually defensible

## Important rule

Later lots should inherit runtime patterns established in earlier lots, not reinvent them independently.

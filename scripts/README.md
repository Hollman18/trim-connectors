# Scripts

## Canonical subareas
- `repo/` → validación, cobertura, scaffolding y tooling del repositorio
- `preflight/` → utilidades operativas del runtime, readiness y ejecución local

## Compatibility wrappers
Top-level scripts remain available for compatibility, but canonical maintenance should prefer the subarea layout above.

## Closure note
For the frozen local baseline, `scripts/preflight/` is part of the active runtime surface and `scripts/repo/` is part of the active repo-governance toolchain.

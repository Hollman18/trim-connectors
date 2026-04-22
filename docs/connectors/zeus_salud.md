# Zeus Salud

- Connector id: `zeus_salud`
- Category: `erp`
- Status: `implemented-locally-hardened`
- Compatibility status: `local_validated_remote_pending`
- Auth type: `credentials` (used here only as the closest repo-supported manifest type; the implemented surface is file-export based and read-only)

## What this connector actually covers

This connector models **Zeus Salud** through **exported JSON/XML artifacts** associated with healthcare billing and **RIPS / FEV** workflows.

It supports:

- local file or directory input
- JSON export parsing
- XML export parsing
- summary and full read modes
- filtering by format, document kind, invoice number, transaction id, and detected key/tag
- discovery/preview of detected export files
- preflight summary for local runtime readiness
- dry-run testing

## Why this scope is honest

Public Siesa material supports the claim that Zeus Salud participates in RIPS/FEV support workflows. We did **not** validate a public live Zeus API, direct database schema, or safe write-capable interface, so those are intentionally out of scope.

## Runtime-facing behavior

- `connect()` validates the configured file/export surface and stores a preflight summary
- `test()` reports the first parseable artifact plus preflight context
- `read()` returns schema-conformant records with request metadata and matched/scanned counters
- `discover()` returns coverage notes, active configuration, and file previews without claiming unsupported live APIs

## Out of scope

- live REST/SOAP APIs not publicly documented and validated
- direct database extraction from customer Zeus databases
- writeback/posting into Zeus
- guarantees about every customer-specific export schema
- fake field-level validation beyond the heuristics actually implemented

## Validation state

Validated locally with unit tests and manifest/schema checks. Real customer-export validation remains pending.

## Dependencies / licensing

- Python standard library only
- no extra SDK
- no additional license burden introduced by this connector implementation

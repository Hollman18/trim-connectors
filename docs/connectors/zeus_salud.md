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
- discovery/preview of detected export files
- dry-run testing

## Why this scope is honest

Public Siesa material supports the claim that Zeus Salud participates in RIPS/FEV support workflows. We did **not** validate a public live Zeus API, direct database schema, or safe write-capable interface, so those are intentionally out of scope.

## Out of scope

- live REST/SOAP APIs not publicly documented and validated
- direct database extraction from customer Zeus databases
- writeback/posting into Zeus
- guarantees about every customer-specific export schema

## Validation state

Validated locally with unit tests and manifest/schema checks. Real customer-export validation remains pending.

## Dependencies / licensing

- Python standard library only
- no extra SDK
- no additional license burden introduced by this connector implementation

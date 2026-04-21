# Observability Envelope Model

## Purpose

Define how future runtime outputs should be wrapped into normalized operational evidence.

## Envelope sections

### Identity
- tenant
- connection
- connector
- operation kind
- runtime mode
- host profile

### Timing
- started_at
- finished_at
- duration_ms

### Outcome
- status
- error_code if any
- result_summary
- caveats

### Evidence
- summary object (always present)
- health signal if applicable
- audit signal if applicable
- operation-specific evidence block

## Rule

Connector-local output may be attached or referenced, but the envelope should remain platform-normalized and comparable across connector families.
The envelope should always include the operation summary and may include health/audit signals depending on operation kind and platform interpretation needs.

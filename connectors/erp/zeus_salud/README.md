# Zeus Salud Connector

## Scope

This connector intentionally models the most realistic public integration surface we could validate for **Zeus Salud** (today represented under Siesa):

- **read-only consumption of exported JSON/XML artifacts**
- especially exports used in **RIPS / FEV (Factura Electrónica de Venta)** workflows
- local parsing, summarization, and discovery of file-based exports

## Why this scope

Public Siesa material clearly references Zeus Salud in the context of:

- RIPS as support for FEV
- healthcare billing and compliance workflows
- generation/management of support artifacts

What we **did not** find and therefore **did not invent**:

- a public Zeus Salud REST API suitable for catalog representation
- a validated direct database schema for customer-safe extraction
- a trustworthy write-capable integration surface we could claim honestly

So this connector is deliberately strong **within a file-export surface** and conservative outside it.

## Supported inputs

- A single `.json` export file
- A single `.xml` export file
- A directory containing `.json`/`.xml` files

## Example config

```json
{
  "export_path": "/data/zeus_salud/exports",
  "mode": "auto",
  "recursive": true,
  "file_limit": 25
}
```

## Example read

### Summary mode

```python
connector.read({
  "mode": "summary"
})
```

### Full mode

```python
connector.read({
  "mode": "full",
  "include_raw": true,
  "file_limit": 5
})
```

## Output behavior

The connector extracts, when present:

- invoice number
- transaction identifier
- detected top-level keys/tags
- user count
- services count
- small previews of users and services

## Maturity note

**Implemented locally, real validation pending.**

What is validated locally:

- JSON parsing
- XML parsing
- directory discovery
- dry-run behavior
- schema-conformant connector payloads

What still needs a customer environment:

- sample exports from a real Zeus Salud installation
- confirmation of export naming conventions
- confirmation of field names used by the customer’s Zeus/Siesa deployment

## Compliance / licensing

- Uses only Python standard library
- No proprietary SDK required
- No inferred scraping of private systems
- No writeback or transactional mutation

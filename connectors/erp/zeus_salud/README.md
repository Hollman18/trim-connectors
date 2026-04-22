# Zeus Salud Connector

## Scope

This connector intentionally models the most realistic public integration surface we could validate for **Zeus Salud** (today represented under Siesa):

- **read-only consumption of exported JSON/XML artifacts**
- especially exports used in **RIPS / FEV (Factura Electrónica de Venta)** workflows
- local parsing, summarization, filtering, preflight, and discovery of file-based exports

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

`export_path` also supports `env:VARIABLE_NAME` resolution.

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

### Filtered read

```python
connector.read({
  "mode": "summary",
  "format": "json",
  "document_kind": "rips_fev_bundle",
  "invoice_number": "FEV-9001"
})
```

Supported read filters:

- `format`: `json` or `xml`
- `document_kind`
- `invoice_number`
- `transaction_id`
- `contains_key` / `contains_tag`

## Output behavior

The connector extracts, when present:

- invoice number
- transaction identifier
- detected top-level keys/tags
- user count
- services count
- small previews of users and services

Runtime-facing metadata also includes:

- request summary
- preflight summary in `test()` and dry-run reads
- matched/scanned file counts
- matched file list
- format/document kind counters

## Discover / preflight

`discover()` reports:

- implemented coverage notes
- active configuration summary
- dry-run preflight when applicable
- file preview and lightweight aggregate counts when connected to real local exports

## Maturity note

**Implemented locally, real validation pending.**

What is validated locally:

- JSON parsing
- XML parsing
- directory discovery
- dry-run behavior
- query filtering
- preflight and discover behavior
- schema-conformant connector payloads

What still needs a customer environment:

- sample exports from a real Zeus Salud installation
- confirmation of export naming conventions
- confirmation of field names used by the customer’s Zeus/Siesa deployment
- confirmation of real-world export variability across sites/versions

## Compliance / licensing

- Uses only Python standard library
- No proprietary SDK required
- No inferred scraping of private systems
- No writeback or transactional mutation

# siemens_opcenter

- Category: mes
- Status: implemented-locally-hardened
- Runtime: python
- Auth: basic, bearer, api_key_header, session, none
- Recommended library: requests

## Scope chosen

This connector is **not** a blanket claim over all Siemens Opcenter products.

It is implemented for the most defensible local integration path for this repo: **a Siemens Opcenter northbound HTTP surface that behaves like OData/REST**, especially for Opcenter Execution-style environments where service-document inspection, `$metadata` discovery and entity-set reads are realistic patterns.

That choice is more maintainable and testable locally than pretending to support proprietary Java/.NET client SDKs, SOAP/WCF stacks or thick-client automation that cannot be validated in this repo without a real customer environment.

## Covered surface

- connect
- test
- read
- discover
- OData service document reads
- `$metadata` reads
- entity-set reads with query options
- generic HTTP request mode
- `@odata.nextLink` pagination
- basic / bearer / API-key-header / session-cookie auth
- dry-run request preview
- retries, structured errors and sanitized logging
- config profiles

## Explicitly out of scope

- Opcenter APS / scheduling engine APIs
- SOAP / WCF / proprietary desktop-client integrations
- non-HTTP proprietary Siemens SDKs
- write/update/create/delete operations
- workflow execution semantics specific to one Opcenter deployment
- guarantees about exact entities or paths present in a live tenant

## Minimal config

```json
{
  "connector_id": "siemens_opcenter",
  "base_url": "https://opcenter.example.com",
  "odata_base_path": "/api/odata",
  "service_root": "Execution",
  "auth_mode": "bearer",
  "access_token": "${OPCENTER_TOKEN}",
  "timeout_seconds": 30,
  "max_retries": 3,
  "verify_tls": true
}
```

## Example reads

### Service document

```json
{
  "operation": "service_document",
  "root": "Execution",
  "response_mode": "json"
}
```

### Metadata

```json
{
  "operation": "metadata",
  "root": "Execution",
  "response_mode": "text"
}
```

### Entity set read

```json
{
  "operation": "entity_set",
  "root": "Execution",
  "entity_set": "Orders",
  "select": "Id,Name,Status",
  "filter": "Status eq 'Active'",
  "limit": 100,
  "max_pages": 3
}
```

### Dry run

```json
{
  "operation": "entity_set",
  "root": "Execution",
  "entity_set": "Orders",
  "limit": 10,
  "dry_run": true
}
```

## Notes

Actual Opcenter deployments vary heavily by edition, version, enabled modules, reverse proxy layout, security model and published entity sets. The only acceptable remaining gap after local implementation is live validation against a real Opcenter environment.

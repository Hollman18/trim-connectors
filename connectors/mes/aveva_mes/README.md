# aveva_mes

- Category: mes
- Status: implemented-locally-hardened
- Runtime: python
- Auth: basic, bearer, pat, api_key_header, session, none
- Recommended library: requests

## Scope chosen

This connector is **not** a blanket claim over every historical AVEVA MES integration surface.

It is implemented for the most defensible local path for this repo: **an AVEVA MES northbound HTTP surface that behaves like OData/REST**, where service-document inspection, `$metadata` discovery, entity-set reads and adjacent REST requests are realistic integration patterns.

That choice is more honest and maintainable than pretending broad support for proprietary Windows-only SDKs, undocumented database coupling or vendor-specific stacks that cannot be validated locally in this repository.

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
- basic / bearer / PAT / API-key-header / session-cookie auth
- dry-run request preview
- retries, structured errors and sanitized logging
- config profiles

## Explicitly out of scope

- proprietary thick-client or Windows-only SDK automation
- undocumented direct database integration as the primary path
- SOAP/WCF claims without a validated target surface
- write/update/create/delete operations
- tenant-specific business workflows or transactions
- guarantees about exact entities or paths present in a live environment

## Minimal config

```json
{
  "connector_id": "aveva_mes",
  "base_url": "https://mes.example.com",
  "odata_base_path": "/api/odata",
  "service_root": "MES",
  "auth_mode": "bearer",
  "access_token": "${AVEVA_MES_TOKEN}",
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
  "root": "MES",
  "response_mode": "json"
}
```

### Metadata

```json
{
  "operation": "metadata",
  "root": "MES",
  "response_mode": "text"
}
```

### Entity set read

```json
{
  "operation": "entity_set",
  "root": "MES",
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
  "root": "MES",
  "entity_set": "Orders",
  "limit": 10,
  "dry_run": true
}
```

## Notes

Actual AVEVA MES deployments vary by version, enabled modules, reverse proxy layout, security model and published entities. The only acceptable remaining gap after local completion is live validation against a real AVEVA MES environment.

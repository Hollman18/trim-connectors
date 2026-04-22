# Ignition Tag Historian

## Integration strategy selected
For this repo, the realistic external integration path is:

1. connect to the Ignition gateway over HTTP(S)
2. validate gateway reachability with `/StatusPing`
3. call **Web Dev** or another custom HTTP resource that wraps:
   - `system.tag.readBlocking`
   - `system.tag.browse`
   - `system.tag.queryTagHistory`

This avoids pretending there is a universal public REST API for all Ignition historian deployments.

## Covered variants
### Covered
- Ignition gateways exposing Web Dev resources under `/system/webdev/<project>/...`
- custom gateway HTTP resources with non-default paths
- historian wrappers returning JSON arrays, `results`, `records`, `rows`, or `columns + rows`
- auth via none/basic/bearer/session cookie

### Not covered directly
- module SDK code running in-process inside Ignition
- direct SQL/JDBC access to the historian database
- automatic deployment of the Web Dev project/resources
- administrative APIs for gateway/project/module lifecycle

## Recommended wrapper contract
### Current tag values
`POST /api/v1/tags/read`
```json
{
  "paths": ["[default]Plant/Line1/Speed"]
}
```

### Tag browse
`POST /api/v1/tags/browse`
```json
{
  "path": "[default]",
  "filter": {"tagType": "AtomicTag"},
  "recursive": true,
  "max_results": 200
}
```

### Historian query
`POST /api/v1/tags/history`
```json
{
  "paths": ["[default]Plant/Line1/Speed"],
  "start_date": "2026-04-19T00:00:00Z",
  "end_date": "2026-04-19T01:00:00Z",
  "return_size": 60,
  "aggregation_mode": "Average"
}
```

## Runtime-facing semantics implemented
- source metadata is explicitly historian-facing (`product=ignition_tag_historian`)
- `read()` and `test()` preserve endpoint traceability for history/browse wrappers
- `discover()` adds alias-specific historian notes instead of looking like a generic Ignition connector
- dataset-style `columns + rows` payloads and already-normalized array payloads both map cleanly into shared records

## Local maturity
Local implementation is complete for config validation, request shaping, retries, errors, discover behavior, docs, manifests and tests. Remaining uncertainty is only the target Ignition environment.

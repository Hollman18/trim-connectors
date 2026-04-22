# rest_api

- Category: integrations
- Status: implemented-v2-hardened
- Auth: apikey base manifest, but runtime supports none/apikey/bearer/basic/oauth2_client_credentials/custom_header
- Recommended library: requests

## Purpose
Generic REST connector intended as a serious foundation for real enterprise APIs, not just a scaffold.

## What it supports
- custom HTTP methods (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`, etc.)
- custom headers and default query params
- JSON, form, raw body and base64-decoded binary request payloads
- auth modes: none, API key header/query, bearer token, basic auth, OAuth2 client credentials, arbitrary auth header
- nested `env:VAR_NAME` resolution inside headers/default params/token payloads
- optional OAuth2 token exchange using HTTP Basic auth and JSON or form bodies
- configurable pagination strategies with cursor, next URL, page, offset/limit and link-header traversal
- named `profiles` for reusable request templates (path/method/params/headers/pagination/etc.) with query-level overrides
- dry-run request preview with sensitive headers redacted
- structured HTTP error mapping with retries for transient conditions
- JSON, text and binary/non-JSON response normalization
- optional health check and OpenAPI/discovery endpoint fetch, including OpenAPI endpoint/auth summary when available
- runtime-facing metadata passthrough such as `request_url`, `record_count`, `visited_urls` and normalized response metadata from paginated reads

## Minimal config
```json
{
  "connector_id": "rest_api",
  "auth_type": "apikey",
  "timeout_seconds": 30,
  "required_fields": ["base_url"]
}
```

## Example configs

### API key in header
```json
{
  "base_url": "https://api.example.com",
  "auth_mode": "apikey",
  "api_key": "env:EXAMPLE_API_KEY",
  "api_key_name": "X-API-Key",
  "headers": {
    "Accept": "application/json"
  }
}
```

### Bearer token
```json
{
  "base_url": "https://api.example.com",
  "auth_mode": "bearer",
  "access_token": "env:EXAMPLE_ACCESS_TOKEN"
}
```

### OAuth2 client credentials
```json
{
  "base_url": "https://api.example.com",
  "auth_mode": "oauth2_client_credentials",
  "token_url": "https://auth.example.com/oauth/token",
  "client_id": "env:EXAMPLE_CLIENT_ID",
  "client_secret": "env:EXAMPLE_CLIENT_SECRET",
  "scope": "read:assets",
  "token_headers": {
    "Accept": "application/json"
  }
}
```

### Pagination by page number
```json
{
  "base_url": "https://api.example.com",
  "pagination": {
    "strategy": "page",
    "page_param": "page",
    "page_size_param": "page_size",
    "page_size": 100,
    "max_pages": 5
  }
}
```

### Reusable profile
```json
{
  "base_url": "https://api.example.com",
  "profiles": {
    "assets": {
      "path": "/v1/assets",
      "method": "GET",
      "record_path": "data.items",
      "pagination": {
        "strategy": "cursor",
        "cursor_path": "data.next_cursor",
        "cursor_param": "cursor",
        "max_pages": 10
      }
    }
  }
}
```

## Read query examples

### GET JSON collection
```python
connector.read({
  "path": "/v1/assets",
  "method": "GET",
  "params": {"site": "mx-01"},
  "record_path": "data.items"
})
```

### Reusing a profile with overrides
```python
connector.read({
  "profile": "assets",
  "params": {"site": "mx-01"}
})
```

### POST JSON body
```python
connector.read({
  "path": "/v1/search",
  "method": "POST",
  "json": {"status": "open", "limit": 50}
})
```

### Text response
```python
connector.read({
  "path": "/health",
  "response_mode": "text"
})
```

### Binary response
```python
connector.read({
  "path": "/report.pdf",
  "response_mode": "binary",
  "binary_encoding": "base64"
})
```

## Notes
- The connector always returns the common Trim JSON envelope.
- HTTP 429 and 5xx are mapped as transient/retriable errors.
- HTTP 401/403 become auth errors; 404 is read_error; 409/422 and other non-retriable 4xx become permanent_connection_error.
- Non-JSON responses are preserved as text or encoded binary instead of crashing.
- `discover()` can list configured profiles even without a live call, and when pointed at an OpenAPI document it summarizes title/version/auth schemes and sample endpoints.
- This is a robust generic base, but real production readiness still depends on validating the target API contract, auth flow and pagination behaviour in the destination environment.

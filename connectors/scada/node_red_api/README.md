# node_red_api

## Scope
`node_red_api` is the Trim connector for the **Node-RED Admin HTTP API**.

It covers:
- `/auth/login`
- `/auth/token`
- `/settings`
- `/diagnostics`
- `/flows`
- `/flows/state`
- `/flow/:id`
- `/nodes`
- `/nodes/:module`
- `/nodes/:module/:set`

It does **not** cover arbitrary HTTP endpoints exposed by user flows (`http in` / `http response`).
That surface should be modeled by **`node_red_flow_api`**.

## Runtime decision
- **Runtime:** Python
- **HTTP library:** `requests`

Reason:
- Node-RED’s real external integration surface for admin/runtime inspection is plain HTTP.
- The repo’s connector core, retries, tests and payload envelope are already Python-first.
- There is no need for a heavier SDK or embedded Node runtime just to consume the admin API.

## Supported auth modes
- `none`
- `credentials` → exchanges `username/password` at `/auth/token`
- `bearer` → uses a pre-provided access token
- `basic` → fallback for reverse-proxy/non-standard deployments
- `auto` → picks `bearer`, then `credentials`, then `none`

## Minimal config
```json
{
  "connector_id": "node_red_api",
  "base_url": "http://node-red.local:1880",
  "auth_mode": "credentials",
  "username": "env:NODERED_USERNAME",
  "password": "env:NODERED_PASSWORD"
}
```

## Optional config
```json
{
  "admin_root": "/",
  "api_version": "v2",
  "verify_tls": true,
  "dry_run": false,
  "preflight_auth_login": true,
  "preflight_on_connect": true,
  "max_retries": 3,
  "retry_total_time_budget_seconds": 20,
  "retry_base_delay_seconds": 0.5,
  "retry_backoff_multiplier": 2.0,
  "retry_max_delay_seconds": 4.0,
  "discover_preview_limit": 25
}
```

## Read operations
- `settings`
- `diagnostics`
- `flows`
- `flow`
- `flow_state`
- `nodes`
- `module`
- `module_set`
- `auth_login`
- `request` (generic admin API GET/HTTP request under the configured admin root)

Result normalization adds runtime-friendly fields such as:
- flow records: `flow_id`, `tab_id`, `flow_kind`, `node_type`, `is_config_node`
- module records: `module_id`, `module`, `module_enabled`
- metadata: `api_version`, `rev` and safe request previews

### Example: settings
```json
{
  "operation": "settings"
}
```

### Example: flow list
```json
{
  "operation": "flows"
}
```

### Example: single flow
```json
{
  "operation": "flow",
  "flow_id": "396c2376.c693dc"
}
```

### Example: installed nodes
```json
{
  "operation": "nodes"
}
```

### Example: generic admin request
```json
{
  "operation": "request",
  "method": "GET",
  "path": "/nodes/node-red/function"
}
```

## Test behavior
`test()` checks live admin reachability through:
1. `GET /auth/login`
2. `GET /settings`

The live response also includes `admin_root`, `api_version` and a `preflight_summary` suitable for runtime-facing traces.

In `dry_run`, it validates config and returns a safe request preview without making a network call.

## Discover behavior
`discover()` reports:
- connector scope and limitations
- auth scheme summary
- runtime version / `httpNodeRoot`
- installed node set preview plus module count
- flow inventory preview and `rev` when using v2 flows response

## Local maturity
Implemented-v2 locally and unit-tested.

Still environment-dependent:
- real Node-RED instance
- real admin auth config and permissions
- real flows/modules installed on target runtime

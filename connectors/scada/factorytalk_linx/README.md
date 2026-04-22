# factorytalk_linx

FactoryTalk Linx connector implemented with **explicit scope: northbound OPC UA exposure from FactoryTalk Linx / FactoryTalk Linx Gateway**.

## What this connector actually covers
- connect/test/read/discover over the exposed OPC UA endpoint
- Linx-specific alias normalization and scope validation
- profiles and multi-tag reads
- advisory `preflight_on_connect` metadata to help runtime traces and real-validation prep

## Runtime-facing behavior added/strengthened
- `connect()` now stores a preflight summary with endpoint/namespaces/Objects preview when possible
- `test()` exposes scope + preflight metadata instead of only a thin connectivity flag
- `read()` keeps generic OPC UA hardening and adds coverage/scope/preflight metadata for friendlier result mapping
- `discover()` returns Linx-specific scope notes plus browse preview metadata carrying the same preflight context

## Explicitly out of scope
- proprietary FactoryTalk Linx admin/config APIs
- FactoryTalk View native runtime objects
- OPC DA/DCOM
- writes/commands back into OT systems
- any Rockwell surface that is not the exposed OPC UA endpoint

## Minimal config
```json
{
  "host": "factorytalk-linx.company.local",
  "port": 4840,
  "username": "svc_trim",
  "password": "env:FACTORYTALK_LINX_PASSWORD"
}
```

## Alias-friendly config
```json
{
  "factorytalk_linx_host": "factorytalk-linx.company.local",
  "factorytalk_linx_port": 4840,
  "factorytalk_linx_family": "linx_gateway",
  "factorytalk_linx_surface": "opcua",
  "preflight_on_connect": true,
  "username": "svc_trim",
  "password": "env:FACTORYTALK_LINX_PASSWORD"
}
```

## Remaining real-environment dependencies
- reachable FactoryTalk Linx / Linx Gateway OPC UA deployment
- valid credentials and enabled auth/security mode
- real node ids, namespace layout, and tag visibility
- environment-specific certificate/trust validation

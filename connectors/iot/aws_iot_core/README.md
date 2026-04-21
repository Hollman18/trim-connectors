# aws_iot_core

- Category: iot
- Status: implemented-v2-hardened
- Auth: credentials
- Runtime: python
- Recommended library: boto3 + botocore

## Scope implemented

This connector implements a realistic **AWS IoT Core control-plane + data-plane** path for local use:

- **Control plane (`iot`)**
  - resolve account data endpoint with `DescribeEndpoint`
  - inspect registry objects with `DescribeThing`
  - inspect thing groups with `DescribeThingGroup`
  - enumerate registry inventory with `ListThings` and `ListThingGroups`
- **Data plane (`iot-data`)**
  - read classic or named **Device Shadows** with `GetThingShadow`
  - enumerate named shadows for a thing with `ListNamedShadowsForThing`

This is the most defensible scope for this repo because it gives real operational value without pretending to implement the whole AWS IoT estate.

## Explicitly not covered in this connector

- long-lived MQTT publish/subscribe sessions over mTLS/WebSocket
- device certificate provisioning / policy creation / JITP/JITR
- Jobs execution / command-and-control
- Rules Engine authoring
- Fleet Indexing advanced query/search
- Greengrass / SiteWise / Events / TwinMaker
- writes back to shadows

## Why Python + boto3

- official and stable AWS SDK path for this repo’s Python-first strategy
- supports both IoT control plane and IoT data plane in one dependency family
- botocore gives retry, timeout and endpoint configuration primitives
- locally testable through pure mocks without needing a real AWS account

## Authentication supported

One of:

1. **AWS default credential chain**
   - environment variables
   - shared credentials file
   - instance/task role
2. **Explicit static keys**
   - `aws_access_key_id`
   - `aws_secret_access_key`
   - optional `aws_session_token`
3. **Named profile**
   - `profile`

Do not combine `profile` with explicit static keys.

## Minimal config

```json
{
  "region": "us-east-1"
}
```

## Recommended config

```json
{
  "region": "us-east-1",
  "thing_name": "press-01",
  "shadow_name": "telemetry",
  "connect_check": "describe_endpoint",
  "timeout_seconds": 10,
  "connect_timeout_seconds": 5,
  "read_timeout_seconds": 10,
  "max_retries": 3,
  "discover_max_results": 25
}
```

## Optional config fields

- `host` or `endpoint`: explicit AWS IoT data endpoint override
- `endpoint_type`: defaults to `iot:Data-ATS`
- `profile`
- `aws_access_key_id`
- `aws_secret_access_key`
- `aws_session_token`
- `thing_name`
- `shadow_name`
- `connect_check`: `none` | `describe_endpoint` | `list_things`
- `include_groups_in_discover`: default `true`
- `include_named_shadows_in_discover`: default `true`
- `dry_run`

## connect()

`connect()` builds:

- a boto3 `Session`
- an `iot` client in the configured region
- the account-specific IoT data endpoint via `DescribeEndpoint` unless `host`/`endpoint` is already supplied
- an `iot-data` client pointed at `https://<endpoint>`

If `dry_run=true`, the connector validates config shape and simulates a resolved endpoint without calling AWS.

## test()

`test()` returns structured evidence that the connector is ready:

- connection mode and endpoint details
- a fresh `DescribeEndpoint` result
- if `thing_name` is configured, a `ListNamedShadowsForThing` sample

## read()

Supported operations:

### 1) Default/classic shadow

```json
{
  "operation": "thing_shadow",
  "thing_name": "press-01"
}
```

### 2) Named shadow

```json
{
  "operation": "named_shadow",
  "thing_name": "press-01",
  "shadow_name": "telemetry"
}
```

### 3) Thing metadata

```json
{
  "operation": "thing",
  "thing_name": "press-01"
}
```

### 4) Thing group metadata

```json
{
  "operation": "thing_group",
  "thing_group_name": "line-a"
}
```

All reads return the common Trim JSON envelope.

## discover()

`discover()` returns a flat list of entities such as:

- things
- thing groups
- named shadows

Discovery is intentionally inventory-oriented rather than pretending to be a full AWS asset model.

## Error handling and retries

- config mistakes return structured `config_error`
- credential/policy failures are mapped to `auth_error`
- throttling/endpoint failures are mapped to transient connection errors where possible
- botocore adaptive retries are configured
- the shared repo retry wrapper is also used around API calls
- logs are structured and redact AWS secrets

## Local maturity honest status

`implemented-v2-hardened`

Why not higher:

- no real AWS account validation evidence in this repo
- no real thing/shadow/policy/cert inventory exercised here
- no proof yet of production IAM policy breadth or tenancy edge cases

## Environment-only debt remaining

Only these are still outside local completion:

- real AWS account / region resources
- real credentials / role / profile
- real thing names, groups and named shadows
- real IAM policies allowing the selected APIs
- real account endpoint resolution result

# Platform Error Model

## Purpose

Define how northbound consumers should see errors coming from the connector platform.

## Rule

Consumers should receive **structured platform errors**, not only raw runtime exceptions.

## Error fields
- `code`
- `message`
- `retryable`
- `approvalRequired`
- `details`

## Canonical examples
- `config_error`
- `auth_error`
- `read_error`
- `discover_error`
- `test_error`
- `policy_denied`
- `approval_required`
- `temporarily_blocked`
- `rate_limit`
- `transient_connection_error`
- `permanent_connection_error`
- `unsupported_operation`
- `unsupported_mode`
- `tenant_scope_error`
- `secret_resolution_error`

## Mapping rule

Connector-specific errors should be mapped upward into a normalized platform-facing code where possible.

## Policy rule

An operation blocked by policy is not the same as a runtime failure.
Those should remain distinguishable.

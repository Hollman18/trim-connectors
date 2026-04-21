# Retries

Retry policy for `trim-connectors`.

## Goals
- avoid immediate failure on transient errors
- avoid infinite retry loops
- keep connector latency bounded
- preserve structured JSON errors

## Standard policy
- max retries: 3
- base delay: 0.5s
- exponential backoff multiplier: 2.0
- max delay: 4.0s

## Retry only for transient failures
Typical transient cases:
- timeouts
- temporary network resets
- 502/503/504 upstreams
- temporary service unavailability
- some rate limit scenarios

Do not retry blindly on:
- invalid credentials
- schema mismatch
- permission denied
- invalid config
- unsupported endpoint

## Implementation
Shared implementation lives in:
- `core/retry.py`

## Connector guidance
- use shared retry wrapper around connect/read calls when the backend is network-bound
- keep total connector execution under operational timeout targets
- always convert final failure into schema `status: error`

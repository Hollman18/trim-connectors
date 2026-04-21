# Runtime Result Mapping

## Purpose

Define how connector-local outputs should become normalized platform outputs.

## Mapping requirements

A runtime result should normalize at least:
- `status`
- `error_code`
- `result_summary`
- `caveats`
- operation-specific evidence block
- observability linkage

## Mapping principle

Connector-local output may be richer or more irregular.
The runtime layer must normalize it without pretending false uniformity.

## Minimum status set
- `success`
- `partial`
- `failed`
- `blocked`
- `approval_required`
- `dry_run`

## Rule

The platform runtime should own result normalization rather than relying on each connector to define platform semantics independently.

## Relationship to observability

The normalized runtime result should be the primary source for the Stage 3 operation summary and observability envelope, rather than forcing observability layers to reinterpret raw connector outputs independently.

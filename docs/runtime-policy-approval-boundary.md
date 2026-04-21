# Runtime Policy and Approval Boundary

## Purpose

Define where runtime enforcement should occur relative to connector execution.

## Boundary principle

Policy and approval decisions should occur before meaningful connector execution begins.

## Minimum outcomes
- `allowed`
- `blocked`
- `approval_required`

## Important distinction

A runtime policy decision is not the same as a connector failure.
Examples:
- `blocked` = platform denied execution before it meaningfully began
- `approval_required` = execution may be possible, but requires explicit approval path
- `failed` = execution was allowed but did not succeed

## Rule

Policy/approval must be interpreted at platform runtime level, not delegated to ad hoc connector-local behavior.

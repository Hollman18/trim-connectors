# Risk and Approval Model

## Purpose

Define the relationship between operation risk and approval requirements.

## Risk levels

### 1. `safe-read`
- read-only
- bounded
- no external state change
- typical examples: `test`, bounded `discover`, simple `read`

### 2. `safe-query`
- broader query surface
- still no intended external state change
- may inspect more metadata or larger bounded data windows

### 3. `guarded-write`
- modifies external state in a bounded/expected way
- should require explicit permission and often approval

### 4. `dangerous-control`
- could affect equipment/process/business-critical workflow
- strong restrictions and approvals expected

### 5. `admin-only`
- privileged/administrative
- typically unavailable to agents and not broadly enabled

## Approval modes

### `none`
Operation may proceed if allowed by policy.

### `human-in-the-loop`
Operation requires a human approval step before execution.

### `role-gated`
Only privileged roles may execute.

### `scheduled-only`
Operation allowed only through scheduled/controlled workflows.

### `always-deny`
Operation is blocked.

## Recommended baseline

- `safe-read` → generally allowed when connector + policy permit
- `safe-query` → allowed selectively
- `guarded-write` → explicit allow + approval path
- `dangerous-control` → rarely enabled, strong approval expected
- `admin-only` → tightly restricted

## Important rule

Risk classification belongs to the operation instance under a policy context, not only to the connector abstractly.
The same connector may participate in low-risk and high-risk operations depending on mode, capability, target action and tenant policy.

## Approval outcome semantics

The platform should distinguish:
- `policy_denied`
- `approval_required`
- `allowed`

These are not interchangeable and should remain visible in audit and responses.

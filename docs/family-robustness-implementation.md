# Family Robustness Implementation

## Purpose

Explain how robustness classification should be used operationally across the repo.

## Intended uses

### 1. Validation planning
- Tier A families should usually lead early lab validation waves
- Tier B families should follow with deployment-specific preflight discipline
- Tier C families should be validated later or only with stronger environment-specific readiness

### 2. Claim discipline
- Tier A does not mean production-ready
- Tier B should not be oversold as low-friction deployment
- Tier C should always carry stronger caution around rollout confidence

### 3. Integrator expectations
- Tier A families are usually the best first candidates for repeatable rollout
- Tier B families need stronger environment prep
- Tier C families often need specialized hosts, hardware or field cooperation

### 4. Stage sequencing
- Stage 1 uses robustness tiers to improve realism
- Stage 2+ should use the same tiers to drive validation and rollout order

## Non-goal

Robustness tiering should not replace connector-specific notes, maturity states, or validation evidence.

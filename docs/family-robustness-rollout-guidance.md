# Family Robustness Rollout Guidance

## Purpose

Translate family robustness into rollout behavior guidance.

## Tier A rollout guidance
- prefer as first-wave lab validation candidates
- use as primary reusable smoke-test families
- suitable for earlier repeatable integration packaging work

## Tier B rollout guidance
- require explicit preflight and deployment-profile checks
- validate against representative real auth/topology conditions before broader confidence claims
- suitable after Tier A, or earlier when business priority is high

## Tier C rollout guidance
- require narrower scope and stronger environment confirmation before attempting rollout
- avoid broad generalization from a single successful deployment
- prefer specialized-host or plant-adjacent planning from the start

## Decision rule

When two connectors have similar business value, prefer earlier rollout for the connector in the stronger robustness tier unless customer reality forces otherwise.

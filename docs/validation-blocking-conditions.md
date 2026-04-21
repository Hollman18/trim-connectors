# Validation Blocking Conditions

## Purpose

Define conditions that should block maturity promotion or further rollout confidence.

## Blocking examples
- host profile mismatch invalidated the run
- runtime/driver/client assumptions were not actually satisfied
- auth or permission scope was narrower than the claimed connector capability
- operation worked only through unrepeatable manual workaround
- observed success did not include the claimed operation class
- evidence capture was incomplete
- environment was not representative enough for the promotion being considered

## Rule

A validation run can still be useful even when promotion is blocked.
The purpose of this model is to preserve honesty, not to discard learning.

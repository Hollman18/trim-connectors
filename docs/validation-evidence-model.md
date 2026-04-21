# Validation Evidence Model

## Purpose

Define the minimum evidence that should exist when claiming real validation progress.

## Evidence examples

- tested environment type (lab / pilot / field)
- connector version/build
- dependency/runtime notes
- target surface summary
- auth mode used
- operation types validated (`test`, `discover`, `read`, `sync`, bounded action if ever allowed)
- scope limitations encountered
- failures or caveats observed
- date and operator/owner

## Important rule

Validation evidence should be durable enough that later reviewers can distinguish:
- what was actually tested
- under what conditions
- with what limitations

Evidence should also be strong enough to justify any later maturity promotion claim, rather than relying on narrative summary alone.

## Non-goal

This phase does not force a final evidence storage backend yet.

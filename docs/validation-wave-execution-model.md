# Validation Wave Execution Model

## Purpose

Define the minimum serious structure for a real validation wave.

## Wave structure

Each validation wave should define:
- target family or connector set
- target environment type (`lab`, `pilot`, `field`)
- owner / operator
- host profile used
- smoke-test profile used
- evidence expectations
- explicit success and non-promotion conditions

## Minimum wave outputs
- run records captured
- evidence captured
- promotion decisions recorded or explicitly deferred
- caveats/blockers documented
- wave outcome recorded as either `promoted`, `not_promoted`, or `deferred`

## Rule

A validation wave is not just a batch of tests.
It is a tracked evidence-producing execution unit.

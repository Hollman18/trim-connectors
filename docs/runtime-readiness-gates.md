# Runtime Readiness Gates

## Purpose

Define gate-style criteria to prevent premature execution attempts.

## Gate G1 — Runtime package readiness
Questions:
- are required Python packages importable?
- are external drivers/clients present when required?

## Gate G2 — Host profile fit
Questions:
- does the actual host match the expected host profile for the family?
- is the host below minimum readiness level?

## Gate G3 — Network/security readiness
Questions:
- is the target reachable from the actual host?
- are auth/TLS/security materials available?

## Gate G4 — Bounded first-run readiness
Questions:
- is there a known safe first target?
- is the operation bounded and understood?

## Decision rule

Do not attempt a real first run if any gate that is required for the family remains blocked.

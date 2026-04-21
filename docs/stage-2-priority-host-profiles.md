# Stage 2 Priority Host Profiles

## Purpose

Define the main host profiles that Stage 2 should operationalize.

## Profile H1 — Standard lab/integration host
Typical use:
- REST/SaaS
- messaging
- open relational DBs

Characteristics:
- standard Python runtime
- internet/internal network access
- no specialized field hardware required

## Profile H2 — Prepared integration host
Typical use:
- driver/client-backed DBs
- historian web/API families with auth/runtime caveats
- Kafka with stronger runtime prep

Characteristics:
- explicit driver/client/runtime prep
- stronger TLS/auth/environment configuration
- more disciplined install baseline

## Profile H3 — Plant-adjacent OT host
Typical use:
- OPC-style industrial
- PLC direct TCP families
- some historian or gateway-facing OT families

Characteristics:
- plant network reachability matters
- certificates/security/topology matter
- host may still be software-standard but network placement is critical

## Profile H4 — Specialized field/edge host
Typical use:
- serial/gateway OT
- utility/protection families
- binding/native-runtime-sensitive OT

Characteristics:
- hardware/runtime specialization
- field topology sensitivity
- strongest preflight and runtime assumptions

## Rule

Host profile should be treated as part of readiness planning, not as a maturity claim.

## Alignment with deployment profiles

The Stage 2 host profiles map conceptually to the earlier deployment profiles as follows:
- `H1` ≈ `L1`
- `H2` ≈ `L2`
- `H3` ≈ `E1`
- `H4` ≈ `E2`

The host-profile vocabulary is the more operational Stage 2 lens; the deployment-profile vocabulary remains useful as the higher-level rollout framing.

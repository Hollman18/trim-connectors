# Smoke Test Templates

## Purpose

Define the role of reusable smoke-test templates in preparing for real validation.

## Why smoke-test templates matter

They help standardize the first safe validation pass for a connector family without pretending that one generic script covers every deployment.

## Typical smoke-test goals

- validate connectivity/auth at low risk
- verify minimal discover/read path
- capture timing/basic health
- confirm expected bounded behavior

## Important rule

Smoke tests should be narrow, low-risk, and evidence-friendly.
They are not the same as full certification.
A passed smoke test may contribute initial evidence, but should not by itself trigger automatic promotion to higher maturity states.

## Example template families

- SQL read-only connection smoke test
- REST API auth + bounded read smoke test
- OPC UA endpoint browse + bounded read smoke test
- MQTT bounded subscribe/collect smoke test
- historian bounded query smoke test

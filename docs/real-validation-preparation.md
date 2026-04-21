# Real Validation Preparation

## Purpose

Define how `trim-connectors` should prepare for real-world validation across lab, pilot, and field environments.

## Core principle

Local implementation strength is necessary but not sufficient.
Real validation requires explicit planning, evidence capture, and honest readiness classification.

## Goal of this phase

This phase defines the preparation model for real validation.
It does not claim that real validation has already happened.

## Validation environments

### Lab
Controlled environment with representative infrastructure, simulators, test instances, or non-production endpoints.

### Pilot
Limited real customer or plant deployment with narrow scope and close supervision.

### Field / production-near
Broader real-environment validation under real operating constraints.

## Important rule

A connector should not be promoted beyond its evidence.
Documentation must distinguish clearly between:
- locally implemented/hardened
- lab-validated
- pilot-validated
- field-validated

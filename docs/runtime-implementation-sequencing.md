# Runtime Implementation Sequencing

## Purpose

Define the safest order for future minimum-runtime coding work.

## Recommended sequence

### Step 1
Implement connection resolution and execution request framing.

### Step 2
Implement policy gate boundary and normalized blocked/approval-required outcomes.

### Step 3
Implement dispatcher + runner adapter for bounded `test` and `read` first.

### Step 4
Implement result mapping and observability emission.

### Step 5
Add bounded `discover` semantics.

### Step 6
Add `preflight` semantics in a way that reuses readiness models.

### Step 7
Introduce `sync` as a job boundary instead of overloading inline reads.

## Rule

Runtime implementation should begin with the smallest bounded flow that preserves safety and observability rather than trying to implement all operation kinds equally on day one.

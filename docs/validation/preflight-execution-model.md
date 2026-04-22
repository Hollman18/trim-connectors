# Preflight Execution Model

## Purpose

Move preflight from descriptive guidance toward an executable future model.

## Intended output states

A future preflight should be able to return one of:
- `pass`
- `pass-with-caveat`
- `blocked`
- `unknown`

## Check categories

### 1. Runtime checks
- Python version
- package importability
- external driver/client availability when required

### 2. Network checks
- endpoint/broker/server reachability
- port/protocol expectations
- host placement assumptions

### 3. Security checks
- auth mode inputs present
- TLS/cert/wallet/host-key material available if required
- role/scope preconditions known

### 4. Family-first-run checks
- first bounded target exists
- bounded operation path is known
- expected result shape is known

## Aggregation principle

A family preflight should not claim `pass` if a required category is still blocked.
`pass-with-caveat` is valid when execution may proceed but important environmental warnings remain.

## Intended future shape

This stage does not require implementing the full script runner yet, but it should define the output model strongly enough that later tooling can implement it without redesign.

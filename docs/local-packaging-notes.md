# Local Packaging Notes

## Purpose

Capture the minimum packaging guidance for local/integrated mode.

## Packaging direction

The local runtime should be packageable as a boundary separate from the core Trim application logic.

## Desired characteristics
- reproducible dependency set
- explicit connector runtime dependencies
- clear process/service startup boundary
- observable logs/health output
- safe restart behavior

## Early acceptable forms
- dedicated internal service
- dedicated worker process
- colocated runtime component in same environment as Trim backend

## Avoid as long-term target
- direct unbounded in-process embedding of all connector execution inside the main Trim business backend runtime

## Why
- protocol libraries vary widely
- some connectors have heavy or unusual dependencies
- retries/timeouts/network behavior should not excessively contaminate the business backend process model
- future edge mode becomes harder if no boundary exists early

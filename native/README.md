# Native / Polyglot Connectors

This directory is reserved for connectors implemented outside Python when that is clearly the better engineering choice.

## Allowed runtimes
- dotnet
- java
- go
- cpp

## Rule
A native connector is allowed only if it is materially better than Python for that connector.

## Non-negotiables
- must emit the common JSON schema
- must document build and runtime requirements
- must define how OpenClaw invokes it
- must have a manifest and docs entry
- must return structured errors

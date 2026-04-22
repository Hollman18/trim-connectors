# Runtime Execution Flow

## Purpose

Define the minimum runtime execution flow from request entry to normalized result.

## Flow

1. Receive execution request
2. Resolve connection context (`Connection Resolver`)
3. Evaluate policy/approval boundary (`Policy Gate`)
4. If blocked or approval-required, return normalized policy result
5. If allowed, dispatch operation (`Execution Dispatcher`)
6. Run connector execution through the adapter boundary (`Connector Runner Adapter`)
7. Map connector result/failure (`Result Mapper`)
8. Emit observability objects (`Observability Emitter`)
9. Return normalized runtime output

## Rule

Connector execution should not bypass connection resolution, policy evaluation, or normalized result mapping.

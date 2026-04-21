# Family Smoke Test Profiles

## Purpose

Define the recommended first bounded smoke-test pattern for each major family.

## REST / SaaS / enterprise APIs
Recommended first smoke test:
1. auth/connect
2. test/preflight endpoint
3. one bounded resource read
4. one structured error case

## Messaging / middleware
Recommended first smoke test:
1. connect/auth
2. metadata/preflight
3. bounded queue/topic/sample read
4. one permission or missing-resource error case

## Open relational DBs
Recommended first smoke test:
1. connect
2. health query
3. one bounded read-only query
4. one rejected unsafe-query case if guardrails exist

## Driver/client-backed DBs
Recommended first smoke test:
1. driver/client preflight
2. connect
3. health query
4. one bounded read-only query

## OPC-style industrial
Recommended first smoke test:
1. endpoint reachability/connect
2. namespace or browse preview
3. one bounded read of known nodes
4. one auth/certificate or bad-node error case

## Historian web/API
Recommended first smoke test:
1. auth/connect
2. endpoint/system preflight
3. one current read
4. one bounded history read

## PLC direct TCP families
Recommended first smoke test:
1. connect/session preflight
2. one known-address read
3. one grouped/profile read if supported
4. one bad-address/config error case

## Serial / gateway / field OT
Recommended first smoke test:
1. runtime/adapter preflight
2. connect
3. one known register/object/property read
4. one addressing/config error case

## Utility / protection / specialist OT
Recommended first smoke test:
1. binding/runtime preflight
2. association/connect
3. one bounded known point/object read
4. one topology/auth/map error case

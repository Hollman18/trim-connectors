# Family Preflight Profiles

## Purpose

Define practical preflight profiles by family so future integrators can verify readiness before attempting real validation or deployment.

## Preflight profile: REST / SaaS / enterprise APIs
Check:
- Python package importability
- outbound HTTPS reachability
- tenant/app registration existence
- auth mode inputs available
- scopes/roles confirmed
- API base URL / environment confirmed

## Preflight profile: Messaging / middleware
Check:
- package importability
- broker/server reachability
- TLS/certificate materials if required
- topic/queue/vhost/bucket/project permissions
- bounded smoke-test resource identified

## Preflight profile: Open relational DBs
Check:
- driver importability
- network reachability
- TLS/CA expectations
- read-only credentials
- schema/database scope
- first safe query path identified

## Preflight profile: Driver/client-backed DBs
Check:
- Python package importability
- external driver/client presence on host
- DSN/driver name/runtime mode validated
- TLS/wallet/cert assumptions confirmed
- read-only credentials and scope validated

## Preflight profile: OPC-style industrial
Check:
- runtime package importability
- endpoint reachability from the actual host
- certificate/trust requirements
- auth mode confirmed
- first namespace/node sample identified
- expected browse/read depth bounded

## Preflight profile: Historian web/API
Check:
- HTTP package/auth helper importability
- endpoint publication path confirmed
- integrated auth vs token/basic auth mode confirmed
- sample asset/tag/path identified
- first current/history smoke query identified

## Preflight profile: PLC direct TCP
Check:
- protocol package/runtime available
- plant network reachability from the actual host
- addressing/session/rack-slot/route prerequisites confirmed
- first safe read target identified
- known protocol limitations acknowledged

## Preflight profile: Serial / gateway / field OT
Check:
- adapter/gateway availability
- serial device name or gateway route confirmed
- line settings / bitrate / addressing confirmed
- first safe known object/register identified
- host hardware/runtime assumptions confirmed

## Preflight profile: Utility / protection / specialist OT
Check:
- binding/native runtime availability
- field topology and addressing confirmed
- security/auth/association model confirmed
- real point/object map availability confirmed
- bounded first smoke test defined before connection attempt

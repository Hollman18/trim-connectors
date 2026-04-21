# First-Run Readiness by Family

## Purpose

Define what must be true before the first real execution attempt of a family should be considered worthwhile.

## REST / SaaS / enterprise APIs
Ready when:
- auth inputs exist
- endpoint/environment is correct
- one bounded resource path is chosen
- expected permission scope is known

## Messaging / middleware
Ready when:
- broker/service is reachable
- auth/TLS inputs exist
- one bounded queue/topic/project target is chosen
- expected sample-read behavior is known

## Open relational DBs
Ready when:
- server is reachable
- driver imports successfully
- read-only credentials exist
- one bounded query path is defined

## Driver/client-backed DBs
Ready when:
- external driver/client/runtime is present
- connection mode is known
- first bounded read/query is defined
- runtime path is verified on the actual host

## OPC-style industrial
Ready when:
- endpoint is reachable from the actual host
- security/auth expectations are known
- one namespace/node sample is identified
- browse/read bounds are agreed

## Historian web/API families
Ready when:
- publication path is confirmed
- auth mode is confirmed
- one current and/or history target is identified
- expected payload shape is known

## PLC direct TCP families
Ready when:
- addressing/session assumptions are confirmed
- protocol runtime is available
- one known safe point/register/tag is selected
- first-read failure modes are understood

## Serial / gateway / field OT
Ready when:
- adapter/gateway path is live
- line settings/addressing are known
- first bounded known object/register/property is chosen
- host hardware/runtime assumptions are satisfied

## Utility / protection / specialist OT
Ready when:
- native/binding runtime is present
- security/association/topology model is known
- a real point/object map exists
- one bounded read path is agreed in advance

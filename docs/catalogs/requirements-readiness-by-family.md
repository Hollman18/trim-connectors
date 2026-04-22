# Requirements Readiness by Family

## Purpose

Summarize what "ready to install" should mean for each connector family.

## REST / SaaS / enterprise APIs
Ready means:
- Python packages installed
- auth secrets available
- outbound HTTPS allowed
- tenant/app/scopes confirmed

## Messaging / middleware
Ready means:
- package installed
- broker/server reachable
- auth and TLS configured
- queue/topic/project path chosen for bounded smoke test

## Open relational DBs
Ready means:
- driver installed
- server reachable
- read-only credentials available
- first schema/query target identified

## Driver/client-backed DBs
Ready means:
- Python package plus client/driver installed
- runtime mode/driver name known
- auth/TLS/client path assumptions confirmed
- first bounded read path identified

## OPC-style industrial
Ready means:
- runtime package installed
- actual execution host can reach endpoint
- certificates/auth understood
- first browse/read target identified

## Historian web/API
Ready means:
- endpoint publication path known
- auth mode known
- sample asset/tag/path known
- current/history smoke path identified

## PLC direct TCP
Ready means:
- protocol runtime available
- actual route/rack-slot/addressing known
- first safe read known
- device-side access assumptions acknowledged

## Serial / gateway / field OT
Ready means:
- adapter or gateway in place
- line settings and addressing known
- first safe object/register known
- host has the right physical/runtime access

## Utility / protection / specialist OT
Ready means:
- native/binding runtime available
- topology and association/security model known
- real point/object map available
- bounded first validation step agreed

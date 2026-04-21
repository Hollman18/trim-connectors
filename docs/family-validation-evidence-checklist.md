# Family Validation Evidence Checklist

## Purpose

Define the minimum evidence expected from a real validation pass by family.

## Universal evidence
- connector id / family
- environment type (lab / pilot / field)
- runtime host profile (L1/L2/E1/E2)
- package/driver/runtime notes
- auth mode used
- operations validated
- result summary
- caveats observed
- date and owner

## Family-specific emphasis

### REST / SaaS / enterprise APIs
- tenant/environment name
- scopes/roles confirmed
- rate-limit behavior observed if relevant

### Messaging / middleware
- broker/version or service type
- queue/topic/vhost/project tested
- TLS/auth mode confirmed

### Databases
- server type/version
- driver mode
- schema/database scope
- read-only behavior confirmed

### OPC-style industrial
- endpoint/security mode/policy
- namespace/object sample validated
- certificate/auth behavior noted

### Historian web/API
- publication path/version
- sample asset/tag/path
- current/history evidence

### PLC direct TCP
- addressing/session prerequisites used
- first real point/register confirmed
- device-side access conditions noted

### Serial / gateway / field OT
- adapter/gateway path
- physical/runtime assumptions
- line settings / route assumptions

### Utility / protection / specialist OT
- topology and security model
- real point/object map availability
- binding/runtime observations

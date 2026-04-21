# Language Strategy

This document decides which connectors should remain in Python and which ones should be considered for another runtime.

## Default
Use Python unless there is a strong reason not to.

## Why Python remains primary
- strongest integration velocity
- large ecosystem for APIs, databases and industrial protocols
- ideal for JSON normalization and CLI tooling
- easy OpenClaw execution via `exec`

## When another language is better

### Use .NET / C# when
- the vendor ecosystem is strongly Microsoft-native
- the best-supported SDK is official and maintained in .NET
- Windows COM / OPC-DA / certain enterprise SDKs are easier there

### Use Java when
- enterprise middleware or vendor SDKs are Java-first
- SAP/JCo-like ecosystems or SOAP-heavy enterprise stacks are more mature there

### Use Go when
- the connector will run as a lightweight daemon or edge agent
- static binary distribution matters
- concurrency requirements are high
- low-memory runtime matters

### Use C/C++ bridge only when
- hardware SDKs leave no practical alternative
- a native wrapper is needed and can be isolated safely

## Initial connector language recommendations

| Connector | Keep in Python? | Alternative runtime to consider | Reason |
|---|---|---|---|
| modbus_tcp | yes | no | Python ecosystem is sufficient |
| opcua | maybe | .NET or Go if license/ops issues persist | Python library choice needs review |
| mqtt | yes | Go for edge daemon variant | Python fine for connector logic |
| siemens_s7 | yes | C#/Go only if deployment pain appears | Python workable today |
| ethernet_ip | yes | Go only for special edge/perf scenarios | pycomm3 is good enough |
| sap_s4hana | maybe | Java or vendor-native wrapper | SDK/distribution caveats |
| salesforce | yes | no | Python strong here |
| microsoft_dynamics_365_crm | yes | .NET only if official SDK path proves materially better | Python + MSAL is solid |
| postgresql | yes | no | Python excellent here |
| rest_api | yes | no | Python ideal |

## Non-priority connectors likely to justify non-Python sooner
- opc_da
- certain SAP variants
- some Microsoft enterprise connectors
- proprietary OEM SDK bridges
- high-throughput edge/event daemons

## Mandatory rule
Even if a connector is implemented outside Python:
- it must be registered centrally
- it must emit the same JSON schema
- it must have the same docs standard
- it must be testable from the same harness or via adapter scripts

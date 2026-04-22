# Architecture

## Purpose
`trim-connectors` is a connector platform for industrial and enterprise systems.

The goal is not to force one language for everything.
The goal is to use the best implementation strategy per connector while preserving one operational contract for Trim and OpenClaw.

## Core rule
All connectors, regardless of implementation language, must expose the same execution contract:
- receive config/query input in a predictable way
- return the common JSON schema
- never crash without structured error output
- support `connect`, `test`, `read`, and `discover` semantics

## Recommended architecture

### 1. Python-first platform
Python stays as the main platform for:
- registry
- schema validation
- auth helpers
- common retry policies
- CLI tooling
- documentation generators
- most SaaS, database, REST and message-bus connectors

### 2. Polyglot connector runtime
Some connectors may be implemented in other languages when they are significantly more native, reliable, or easier because of vendor SDKs or protocol ecosystems.

Examples:
- .NET / C#: Microsoft-heavy enterprise SDKs, OPC-DA wrappers, some Windows-only integrations
- Java: SAP/JCo-adjacent or enterprise middleware-heavy ecosystems
- Go: lightweight edge agents, high-concurrency messaging or field connectors
- C/C++ wrappers: when a hardware/SDK binding is only practical through a native layer

## Decision rule per connector
Use Python by default.
Only switch a connector to another runtime if at least one of these is true:
1. the official SDK is significantly better outside Python
2. the Python ecosystem is legally risky or technically weak
3. the protocol/library is much more stable in another language
4. packaging/deployment is materially easier in another language
5. required performance/concurrency is clearly beyond what the Python implementation should own

## Runtime layout

### Python connectors
- live under `connectors/.../.../connector.py`
- use `core/base_connector.py`

### Native/polyglot connectors
- may live under `native/`
- each must still have a manifest and docs entry
- Python registry must know how to invoke them

Suggested structure:

```text
native/
├── dotnet/
│   └── opc_da/
├── java/
│   └── sap_jco/
├── go/
│   └── kafka_edge/
└── cpp/
    └── vendor_sdk_bridge/
```

## Execution contract
Every connector must support a normalized interface even if implemented in another language.

### Input
Can be passed by:
- JSON file path
- stdin JSON
- command flags

### Output
Must always emit the common JSON envelope.

### Error rule
Any runtime failure must be converted into:
- `status: "error"`
- structured `error.code`
- structured `error.message`
- no raw crash dump as the primary output

## Documentation rule
Every connector must have:
1. implementation location
2. runtime/language
3. official SDK/library
4. auth type
5. network requirements
6. minimal config
7. test strategy
8. limitations
9. licensing notes
10. production readiness level

## Maturity levels
- `research`
- `skeleton`
- `implemented-v1`
- `implemented-v2`
- `implemented-v2-hardened`
- `lab-tested`
- `field-tested`
- `production-ready`

## Recommended language strategy by family

### Strong default: Python
- Modbus TCP/RTU
- MQTT
- REST APIs
- PostgreSQL / MySQL / MongoDB
- Salesforce
- HubSpot
- Odoo
- generic SQL/JDBC wrappers via Python-side orchestration

### Likely Python but review per case
- OPC-UA
- Siemens S7
- EtherNet/IP
- Kafka
- InfluxDB
- Airbyte/API connectors

### Consider non-Python implementation sooner
- OPC-DA (often Windows/.NET oriented)
- SAP connectors that depend on vendor-native enterprise SDK flows
- Microsoft-heavy connectors when official .NET tooling is materially better
- field/edge daemons that need static binaries and low memory footprint
- proprietary vendor SDKs with poor Python ergonomics

## North star
Python is the platform.
Polyglot is the escape hatch.
The schema and execution contract are the real product boundary.

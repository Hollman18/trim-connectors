# Connector Manifest Standard

Each connector should have a machine-readable manifest.

## Suggested fields
```json
{
  "connector_id": "modbus_tcp",
  "category": "ot",
  "runtime": "python",
  "entrypoint": "connectors.ot.modbus_tcp.connector:ModbusTCPConnector",
  "status": "implemented-v1",
  "priority": 1,
  "auth_type": "ip_port",
  "recommended_library": "pymodbus",
  "license_status": "approved",
  "compatibility_status": "probable",
  "network_requirements": ["tcp/502"],
  "sdk_requirements": [],
  "supports": ["connect", "test", "read", "discover"],
  "domains": ["raw", "production", "energy"],
  "notes": []
}
```

Estados válidos actualmente reconocidos por el repo: `research`, `skeleton`, `implemented-v1`, `implemented-v2`, `implemented-v2-hardened`, `lab-tested`, `field-tested`, `production-ready`.

## Why this matters
The manifest allows:
- generating docs
- generating registry tables
- checking readiness
- deciding runtime/language per connector
- filtering connectors by auth, category, status or risk

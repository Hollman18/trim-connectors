# dlms_cosem

- Category: ot
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: dlms-cosem

## Purpose
Python-first connector for DLMS/COSEM meters with a realistic local scope:
- direct DLMS wrapper over TCP
- HDLC over serial
- HDLC over TCP for gateways / terminal servers / concentrators exposing a socket
- structured `connect` / `test` / `read` / `discover`
- profiles for known OBIS maps
- dry-run and fake-client-friendly local testing

## Covered target
This connector is for **reading known DLMS/COSEM objects from energy meters or gateways**.

It is realistic for:
- public/no-auth reads
- LLS password reads
- HLS GMAC / HLS Common config plumbing
- reading known interface + OBIS + attribute tuples
- association-view-based browse hints when the meter allows it
- repeatable point bundles through profiles

## Not covered
- writing / actions as a supported repo-facing contract here
- meter-manufacturer-specific provisioning workflows
- magic discovery of correct OBIS maps without meter docs
- validated field claims without a real meter or gateway

## Minimal TCP config
```json
{
  "host": "192.168.1.50"
}
```

## Serial config
```json
{
  "transport": "serial",
  "serial_port": "/dev/ttyUSB0",
  "baudrate": 9600,
  "client_logical_address": 16,
  "server_logical_address": 1,
  "server_physical_address": 1
}
```

## Gateway config
```json
{
  "transport": "gateway",
  "host": "10.10.10.20",
  "port": 4059,
  "client_logical_address": 16,
  "server_logical_address": 1,
  "server_physical_address": 17
}
```

## Read example
```json
{
  "interface": "register",
  "obis": "1.0.1.8.0.255",
  "attribute": 2,
  "name": "active_energy_import_total",
  "engineering_unit": "kWh"
}
```

## Profile example
```json
{
  "host": "192.168.1.50",
  "profiles": {
    "billing_basics": {
      "domain": "energy",
      "points": [
        {
          "name": "meter_clock",
          "interface": "clock",
          "obis": "0.0.1.0.0.255",
          "attribute": 2
        },
        {
          "name": "energy_import_total",
          "interface": "register",
          "obis": "1.0.1.8.0.255",
          "attribute": 2,
          "engineering_unit": "kWh"
        }
      ]
    }
  }
}
```

## Dependency note
Local tests use fake clients. Live runtime expects the `dlms-cosem` Python package plus serial dependencies when using optical head / serial transport.

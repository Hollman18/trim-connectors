# bacnet

- Category: ot
- Status: implemented-locally
- Auth: ip_port
- Recommended library: bacpypes3

## Scope
This connector targets **BACnet/IP** device discovery and generic **ReadProperty** access from the Python runtime used in this repo.

What it covers:
- `connect`
- `test`
- `read`
- `discover`
- dry-run previews
- profiles
- bounded discovery
- partial results
- structured config validation
- retry/backoff plumbing

What it does **not** claim:
- BACnet MS/TP
- write services
- COV subscriptions
- trend log/file services
- full router/BBMD management
- vendor-specific object modeling beyond generic property reads

## Runtime decision
`bacpypes3` is the most reasonable fit for this repo because:
- the repo is Python-first for OT connectors
- BACnet/IP discovery + property reads are realistic with a Python BACnet stack
- it keeps the remaining debt limited to real network/device validation instead of forcing a new runtime

## Minimal config
```json
{
  "host": "192.168.1.40"
}
```

## More realistic config
```json
{
  "host": "192.168.1.40",
  "port": 47808,
  "device_id": 1001,
  "local_bind_host": "0.0.0.0",
  "local_bind_port": 47809,
  "local_network_prefix": 24,
  "discover_timeout_seconds": 3,
  "read_timeout_seconds": 5,
  "discover_enrich_properties": [
    "object-name",
    "vendor-name",
    "model-name"
  ]
}
```

## Read examples
### Single property
```json
{
  "device_id": 1001,
  "object_identifier": "analog-input,1",
  "property_identifier": "present-value"
}
```

### Device property
```json
{
  "device_id": 1001,
  "property_identifier": "object-name"
}
```

### Multiple properties
```json
{
  "requests": [
    {
      "device_id": 1001,
      "object_identifier": "analog-input,1",
      "property_identifier": "present-value"
    },
    {
      "device_id": 1001,
      "object_identifier": "analog-input,1",
      "property_identifier": "status-flags"
    }
  ]
}
```

## Discovery notes
Discovery uses BACnet/IP `Who-Is` / `I-Am` semantics conceptually and can optionally enrich each discovered device with safe reads of common device properties like:
- `object-name`
- `vendor-name`
- `model-name`
- `description`

Real discovery quality depends on:
- broadcast reachability
- BBMD/router/network segmentation
- device responsiveness
- actual object/property support in the field devices

## Dependency note
Live BACnet/IP execution expects `bacpypes3` to be available from `requirements/ot.txt` in the runtime environment. Unit tests do not require a live BACnet network because they run against fake BACnet clients.

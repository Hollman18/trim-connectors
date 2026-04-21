# canbus_canopen

- Category: ot
- Status: implemented-v2-hardened
- Auth: linked
- Recommended library: python-can (+ optional canopen)

## Purpose
Linux-first CAN bus connector with realistic support for:
- raw CAN frame connectivity through `python-can`
- preferred production path via `socketcan`
- deterministic local testing via `python-can` `virtual`
- optional CANopen node scanning and SDO reads via `canopen`

## Minimal config
```json
{
  "connector_id": "canbus_canopen",
  "interface": "socketcan",
  "channel": "can0",
  "bitrate": 500000,
  "timeout_seconds": 10
}
```

## Honest scope
This connector covers transport/session-level CAN and limited CANopen object access.

It does **not** claim to infer the meaning of arbitrary CAN IDs, signals, DBCs, PDO maps or vendor-specific object dictionaries without real target information.

## Notes
- Use `interface=virtual` for local tests without hardware.
- Use `interface=socketcan` for the most realistic Linux deployment path.
- Enable `canopen_enabled=true` only when CANopen node scan/SDO access is actually needed.

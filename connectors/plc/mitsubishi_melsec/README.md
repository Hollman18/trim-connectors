# mitsubishi_melsec

- Category: plc
- Status: implemented-v2-hardened
- Auth: ip_port
- Recommended library: pymcprotocol

## Purpose
PLC-category alias for the canonical OT Mitsubishi MELSEC connector implemented at `connectors/ot/mitsubishi_melsec/connector.py`.

## Minimal config
```json
{
  "host": "192.168.1.50"
}
```

## Notes
- Canonical implementation lives under `connectors/ot/mitsubishi_melsec`.
- Uses MC Protocol over TCP via `pymcprotocol`.
- See `docs/connectors/mitsubishi_melsec.md` for actual supported scope and limitations.

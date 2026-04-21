# mitsubishi_melsec

- Category: ot
- Status: implemented-v2-hardened
- Auth: ip_port
- Recommended library: pymcprotocol

## Purpose
Mitsubishi MELSEC connector over MC Protocol TCP with practical support for 3E/4E framing, typed reads, profiles, retries and honest discover output.

## Minimal config
```json
{
  "host": "192.168.1.50"
}
```

## Notes
- Default integration path is MC Protocol **3E** over TCP via `pymcprotocol`.
- `4E` is exposed because the library implements it, but upstream documents it as not tested.
- This connector reads known devices/addresses; it does not pretend to browse semantic tags from GX Works projects.
- See `docs/connectors/mitsubishi_melsec.md` for full configuration and scope.

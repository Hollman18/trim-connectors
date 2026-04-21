# ethernet_ip

- Category: ot
- Status: implemented-v2
- Auth: ip_port
- Recommended library: pycomm3

## Purpose
Allen-Bradley / EtherNet/IP connector for Logix-family PLCs using `pycomm3`.

## Minimal config
```json
{
  "host": "192.168.1.10"
}
```

## Extended config
```json
{
  "host": "192.168.1.10",
  "slot": 0,
  "path": "192.168.1.10/0",
  "port": 44818,
  "timeout_seconds": 10,
  "init_tags": true,
  "init_program_tags": true,
  "tag_namespace_filter": "",
  "max_read_tags": 32,
  "vendor": "rockwell"
}
```

## Read examples
```json
{
  "tag": "MyDint"
}
```

```json
{
  "tags": ["Program:MainProgram.Counter", "Local:1:I.Data.0"]
}
```

## What the connector does
- builds a pycomm3 connection path from `host` and optional `slot`, or accepts a full `path`
- validates timeout, slot, port and `max_read_tags`
- supports single-tag and multi-tag reads
- returns `partial` when some tags fail and others succeed
- retries transient failures and reconnects once on dropped sessions before failing the read
- includes PLC metadata plus runtime/library risk metadata and an explicit maturity assessment in `test()` and `read()` responses when available
- degrades cleanly when `pycomm3` is missing or the target is unreachable

## Real limitations
- `pycomm3` upstream is no longer actively developed
- upstream README states official support up to Python 3.10, so Python 3.11+ must be treated as compatibility-risk territory
- upstream also states the library is provided "as is" and should not be solely relied upon for critical systems
- there is no clearly superior drop-in replacement for the current Logix-focused scope; `pylogix` and `cpppo` are partial alternatives, not clean swaps
- tag discovery depends on controller upload permissions and can be expensive on large projects
- Micro800 and routed chassis behave differently; `pycomm3` handles part of that internally, but not all Allen-Bradley estates behave the same in the field
- Trim currently ships this as `implemented-v2`: stronger guardrails and tests than v1, with explicit in-band `maturity` metadata, but still below lab-tested because field evidence is missing and the dependency stack remains structurally guarded

## Notes
This connector returns the common JSON schema and avoids crashes on import, connection and tag-read failure paths.

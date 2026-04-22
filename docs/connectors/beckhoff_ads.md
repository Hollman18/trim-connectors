# beckhoff_ads

## Scope

`beckhoff_ads` covers **Beckhoff TwinCAT / ADS** access through the native **ADS protocol** using `pyads`.

This connector is intended for realistic external access to Beckhoff PLC/IPC runtimes where ADS routing and symbol exposure are available.

## What it covers

- ADS connection setup using host + AMS Net ID + AMS port
- Dry-run validation
- Live preflight via ADS state / device info when available
- Symbol reads (`read_by_name` style)
- Raw ADS reads by `index_group` / `index_offset`
- Optional offline catalog lookup for aliases
- Limited discovery when symbol metadata is exposed by the runtime
- Routing helper configuration inputs for local and remote ADS route orchestration
- Retries, structured errors, sanitized logging

## What it does not claim

- Full TwinCAT engineering/project semantics
- Guaranteed symbol discovery on every target
- Write operations
- ADS notifications/subscriptions
- Universal route provisioning across every Beckhoff environment without real runtime validation

## Runtime

- Python
- Library: `pyads`

## Typical real-world requirements

- Reachable Beckhoff/TwinCAT host
- Correct AMS Net ID
- Correct AMS port (commonly `851` for TwinCAT 3 PLC1)
- ADS routes configured in the real environment
- Real symbols and datatypes if reading by name

## Runtime-facing traceability

Los payloads de `read()` y `test()` ahora conservan metadatos útiles para runtime:
- `session`: `host`, `ams_net_id`, `ams_port`, estado de conexión y resumen de route config
- `addressing.symbols`: símbolos pedidos vs. símbolo real resuelto (`requested_symbol` / `symbol`)
- `addressing.raw_items`: `index_group`, `index_offset`, `plc_datatype`, `target`

Esto ayuda a dejar claro qué fue pedido, cómo se resolvió y qué sigue pendiente en validación de campo.

## Read modes

### Symbol read
Use symbol names exposed by the PLC runtime.

### Raw ADS read
Use `index_group`, `index_offset`, and a PLC datatype when working against known low-level addresses.

## Discovery behavior

Discovery is best-effort and honest:
- returns capability/config summary
- may preview symbols via `get_all_symbols()` if the runtime exposes them
- may use offline catalog data when configured
- does **not** pretend universal symbolic browse support

## Remaining real-world validation debt

The only intended remaining debt after local implementation is:
- live Beckhoff/TwinCAT endpoint reachability
- real AMS routing
- real credentials/routes if route orchestration is used
- real symbol/datatype availability
- final compatibility confirmation against the target Beckhoff deployment

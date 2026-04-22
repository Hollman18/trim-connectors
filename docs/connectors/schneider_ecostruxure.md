# schneider_ecostruxure

- Category: scada
- Runtime: python
- Auth: credentials
- Recommended library/SDK: asyncua
- Local maturity: implemented-locally-hardened

## Integration decision
The connector continues to target **Schneider EcoStruxure via standard OPC UA northbound exposure**. This is still the most defensible common-denominator path across the EcoStruxure family.

## Strengthened runtime-facing layer
- advisory `preflight_on_connect`
- `test()` with stronger endpoint/namespace/object visibility and matched namespace hints
- `read()` metadata enriched for mapping/tracing friendliness
- `discover()` now carries preflight metadata alongside family coverage notes
- docs/config/manifest/tests aligned with the runtime semantics

## What remains out of scope
- Schneider family-specific proprietary REST/SOAP/web-service APIs
- engineering/project deployment actions
- historians/reporting paths needing a different transport contract

## Remaining real-environment debt
Only live validation remains: actual endpoint reachability, credentials, trust/certificates, real namespace/node model, and product/license confirmation.

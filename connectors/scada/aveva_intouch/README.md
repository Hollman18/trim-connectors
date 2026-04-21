# aveva_intouch

- Category: scada
- Status: implemented-v2
- Runtime: python
- Auth: credentials
- Recommended library: asyncua
- Covered transport: OPC UA (+ optional CSV/JSON tag catalog)

## Summary
This connector targets **AVEVA / Wonderware InTouch exposed through an OPC UA-capable integration layer**.
In practice that usually means an AVEVA OI Gateway, companion gateway, or equivalent northbound server that presents InTouch values as OPC UA nodes.

To make local implementation genuinely useful, the connector also supports an **optional tag catalog** from CSV or JSON exports. That catalog helps discovery and tag-to-node resolution without pretending to be a full live data path by itself.

## Deliberate scope
Covered:
- connect/test/read/discover over OPC UA
- username/password OPC UA auth when exposed by the server
- basic OPC UA security string setup
- dry-run mode
- optional CSV/JSON tag catalog loading
- tag name to OPC UA node id resolution using the catalog

Not covered:
- native OPC DA/DCOM clients
- SuiteLink or DDE client stacks
- direct InTouch internal runtime APIs
- historian-specific SQL queries
- writes/commands/acknowledgements

## Minimal config
```json
{
  "host": "intouch-gateway.local"
}
```

## Typical config
```json
{
  "endpoint": "opc.tcp://intouch-gateway.local:4840",
  "username": "operator",
  "password": "env:INTOUCH_PASSWORD",
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25,
  "tag_catalog_path": "/data/intouch-tags.csv"
}
```

## Example read
```json
{
  "tags": ["Area1.Pump101.Speed", "Area1.Pump101.Run"]
}
```

If the catalog contains mappings for those tags, the connector will resolve them to node ids automatically. Otherwise it falls back to using the provided tag value as the node id.

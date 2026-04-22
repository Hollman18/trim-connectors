# siemens_wincc

- Category: scada
- Runtime: python
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: asyncua
- Covered transport: OPC UA

## Resumen ejecutivo
`siemens_wincc` quedó endurecido como conector **WinCC vía OPC UA northbound**. La implementación no finge cubrir todas las variantes Siemens; sí deja fuerte la capa runtime-facing local para que la deuda restante sea principalmente validación real.

## Lo reforzado en esta ronda
- `connect()` con `preflight_on_connect` advisory
- `test()` con metadata de endpoints, namespaces y `Objects`
- `read()` con perfiles, aliases `tag/tags`, metadata más friendly para mapping y records con `value_type`/`quality`
- `discover()` con `notes` + `browse_preview` bounded
- config/manifest/docs/tests alineados con el scope real

## Scope real
Sí cubre:
- WinCC Unified / Professional / PC Runtime expuesto por OPC UA
- browse/read/test/discover northbound

No cubre:
- WinCC OA nativo
- historian/archive propietario
- scripting/engineering interno
- writes/commands

## Pendiente real
- endpoint real
- credenciales reales
- certificados/policy reales
- namespace y node ids reales
- confirmación por edición/licencia/versionado Siemens

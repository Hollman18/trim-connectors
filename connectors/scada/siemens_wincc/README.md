# siemens_wincc

- Category: scada
- Status: implemented-v2-hardened
- Runtime: python
- Transport: OPC UA
- Recommended library: asyncua

## Qué cubre realmente
Este conector cubre **Siemens WinCC expuesto northbound por OPC UA**. El objetivo no es fingir cobertura universal de todas las variantes WinCC, sino dejar una capa runtime-facing fuerte y honesta para:

- WinCC Unified / Professional / PC Runtime cuando existe endpoint OPC UA
- lectura single/multi-node
- `test()` con metadata útil de endpoint/namespaces/Objects
- `discover()` acotado para browse preview
- `profiles` de lectura
- `preflight_on_connect` advisory para trazabilidad runtime

## Qué queda explícitamente fuera
- WinCC OA nativo
- historian/archive propietario WinCC
- scripting JavaScript/VBS interno
- escrituras/comandos
- validación exacta por edición/licencia Siemens sin entorno real

## Configuración mínima
```json
{
  "host": "wincc.local"
}
```

## Configuración recomendada
```json
{
  "endpoint": "opc.tcp://wincc.local:4840",
  "username": "operator",
  "password": "env:WINCC_PASSWORD",
  "preflight_on_connect": true,
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25,
  "profiles": {
    "line_1": {
      "domain": "production",
      "node_ids": [
        "ns=3;s=Line1.Speed",
        "ns=3;s=Line1.State"
      ]
    }
  }
}
```

## Lecturas soportadas
Acepta:
- `node_id`
- `tag`
- `node_ids`
- `tags`
- `profile`
- `domain`
- `dry_run`

## Qué añade la capa runtime-facing endurecida
- preflight resumido al conectar (`endpoint_count`, `namespace_count`, `objects_children`, previews)
- metadata de lectura más amigable para mapping (`requested_nodes`, `successful_nodes`, `failed_nodes`, `profile`, `coverage`)
- records con `browse_name`, `display_name`, `value_type`, `quality`, timestamps y `status_code`
- discover con `notes` + `browse_preview` y límites claros

## Qué hay que validar en entorno real
- endpoint OPC UA real expuesto por la edición concreta de WinCC
- credenciales reales
- certificados/policy reales
- namespace y `node_id` de tags reales
- diferencias exactas entre WinCC Unified vs Professional según licencia y versión

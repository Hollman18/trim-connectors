# sepasoft_mes

- Category: mes
- Runtime: python
- Auth: basic, bearer, session, api_key_header, none
- Recommended library/SDK: requests
- License status: review
- Local maturity: implemented-locally-hardened

## Integration decision

La investigación pública apunta a que **Sepasoft MES se despliega sobre Ignition** y que la vía de integración externa más razonable para un conector como este es una **superficie HTTP publicada por el gateway/proyecto**, típicamente usando **Ignition Web Dev** u otro wrapper HTTP custom.

La decisión de diseño fue **no fingir una API REST pública universal de Sepasoft** si el deployment real no la garantiza. En su lugar, el conector implementa el patrón que sí es realista en proyectos Ignition/Sepasoft:

- `GET /StatusPing` para reachability del gateway
- endpoints Web Dev/custom para `health`, `capabilities`, `read` y `discover`
- payloads genéricos que el proyecto remoto traduce a scripting/named queries/logic interna de Sepasoft

## Qué investigué

A nivel público/documental se revisó:

- portal público de Sepasoft (`sepasoft.com`)
- portal de documentación (`docs.sepasoft.com`)
- patrón de despliegue y la realidad de Ignition como host del runtime
- el conector `ignition` ya existente en este repo como baseline técnico comparable

Conclusión práctica:

- Sepasoft está acoplado al ecosistema Ignition
- no conviene prometer una API northbound homogénea para todos los módulos/instalaciones
- la integración más defendible para este repo es **HTTP wrapper sobre Ignition**

## What this connector covers

- `connect`
- `test`
- `read`
- `discover`
- basic/bearer/session/api-key auth
- profile-based query presets
- dry-run request previews
- request/response sanitization
- retries with backoff
- structured HTTP error mapping
- response normalization across multiple JSON shapes
- next-link / cursor / offset-limit pagination
- config-driven discovery endpoints
- partial discovery with endpoint-level error items instead of aborting the whole discover pass
- traceable request metadata (`operation`, `resource`, `resource_path`)

## What it does **not** cover

No cubre ni afirma cubrir automáticamente:

- todas las APIs internas propietarias de Sepasoft
- acceso remoto directo a internals Java/Jython del gateway
- todos los módulos MES/OEE/SPC/Track & Trace sin wrapper publicado
- write/update/delete específicos del proyecto si el wrapper real no existe
- naming real de recursos, filtros o modelos del deployment del cliente

## Runtime decision

**Python + requests**.

Razones:

- la superficie elegida es HTTP(S)
- coincide con los conectores endurecidos del repo
- facilita mocking/pruebas locales exhaustivas
- evita complejidad innecesaria de SDKs/runtimes que no aportan valor local

## Expected config shape

Ver `connectors/mes/sepasoft_mes/config.json`.

Campos típicos:

- `base_url` o `host`/`port`
- `project`
- `integration_mode`
- `auth_mode`
- credenciales/token/cookie según auth
- `healthcheck_path`
- `capabilities_path`
- `read_path`
- `discover_path`
- `profiles`
- settings de retries/timeouts/TLS

## Live-environment unknowns that remain normal

Lo único que queda pendiente por entorno real:

- gateway real
- proyecto/path Web Dev real
- credenciales reales
- roles/permisos reales
- shape real del wrapper
- recursos reales expuestos por la instalación Sepasoft

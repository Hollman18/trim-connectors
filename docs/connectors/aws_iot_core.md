# aws_iot_core

- Category: iot
- Runtime: python
- Auth: credentials
- Recommended library/SDK: boto3 + botocore
- License status: approved
- Status: implemented-v2-hardened

## Qué se investigó y decisión técnica

Para AWS IoT Core había varias rutas posibles:

1. **Solo MQTT/mTLS**
   - más “IoT puro”, pero mala encaje local para este repo sin certificados/cuenta real
   - difícil de validar honestamente sin entorno AWS real
2. **Solo control plane (`iot`)**
   - permite inventario de things/groups, pero no toca el dato operativo más útil
3. **Control plane (`iot`) + data plane de Device Shadows (`iot-data`)**
   - mejor equilibrio para este repo
   - cubre inventario y lectura operativa de estado
   - totalmente razonable con `boto3`
   - testeable localmente con mocks, sin mentir sobre MQTT real

Se eligió la opción **3**.

## Alcance real cubierto

### Control plane
- `DescribeEndpoint`
- `ListThings`
- `DescribeThing`
- `ListThingGroups`
- `DescribeThingGroup`

### Data plane
- `GetThingShadow`
- `ListNamedShadowsForThing`

## Runtime elegido y por qué

**Python + boto3/botocore**.

Motivos:
- oficial de AWS
- consistente con la estrategia Python-first del repo
- soporta control plane y data plane sin inventar SDKs extraños
- botocore aporta retries, timeouts y endpoint configuration
- fácil de mockear y probar localmente

## Implementación hecha

### connect
- normalización robusta de config
- soporte para:
  - default AWS credential chain
  - profile
  - static keys
- resolución de endpoint data-plane vía `DescribeEndpoint` si no se pasa `host`/`endpoint`
- creación de clientes `iot` e `iot-data`
- `connect_check` configurable:
  - `none`
  - `describe_endpoint`
  - `list_things`
- logs estructurados con redacción de secretos AWS

### test
- valida conexión ya establecida
- vuelve a ejecutar `DescribeEndpoint`
- si hay `thing_name`, prueba `ListNamedShadowsForThing`
- devuelve evidencia estructurada, no booleanos crudos

### read
Operaciones soportadas:
- `thing_shadow`
- `named_shadow`
- `thing`
- `thing_group`

Todas devuelven envelope común Trim.

### discover
Devuelve inventario plano de:
- things
- thing groups
- named shadows

con límites configurables y comportamiento prudente.

### Config robusta
- validación de `region`
- validación de combinaciones inválidas (`profile` + static keys)
- alias soportados:
  - `endpoint` → `host`
  - `thing` → `thing_name`
  - `access_key` / `secret_key` / `token` → nombres AWS explícitos
- timeouts y retries configurables

### Errores / retries / logging
- mapeo de errores AWS comunes a:
  - `auth_error`
  - `config_error`
  - `transient_connection_error`
  - `read_error`
- uso de `botocore` con retries adaptativos
- uso adicional del retry compartido del repo
- logging estructurado con secretos redactados

## Qué NO cubre todavía

Deliberadamente fuera de alcance de este conector actual:
- MQTT publish/subscribe real sobre mTLS o WebSockets
- creación/rotación de certificados y políticas
- Jobs
- Rules Engine
- Fleet Indexing queries avanzadas
- Shadow updates / writes
- aprovisionamiento de devices
- Greengrass / IoT SiteWise / otros servicios adyacentes

Eso no es deuda de skeleton; es **scope no implementado**.

## Config recomendada

```json
{
  "region": "us-east-1",
  "thing_name": "press-01",
  "shadow_name": "telemetry",
  "connect_check": "describe_endpoint",
  "timeout_seconds": 10,
  "connect_timeout_seconds": 5,
  "read_timeout_seconds": 10,
  "max_retries": 3,
  "discover_max_results": 25
}
```

## Ejemplos de lectura

### Leer shadow clásico

```json
{
  "operation": "thing_shadow",
  "thing_name": "press-01"
}
```

### Leer named shadow

```json
{
  "operation": "named_shadow",
  "thing_name": "press-01",
  "shadow_name": "telemetry"
}
```

### Leer metadata del thing

```json
{
  "operation": "thing",
  "thing_name": "press-01"
}
```

### Leer metadata del thing group

```json
{
  "operation": "thing_group",
  "thing_group_name": "line-a"
}
```

## Archivos relevantes del conector

- `connectors/iot/aws_iot_core/connector.py`
- `connectors/iot/aws_iot_core/config.json`
- `connectors/iot/aws_iot_core/README.md`
- `manifests/aws_iot_core.json`
- `tests/unit/test_aws_iot_core_connector.py`

## Estado de madurez honesto

**implemented-v2-hardened**.

Sí puede afirmarse localmente porque:
- ya no es skeleton
- usa SDK oficial y APIs reales defendibles
- tiene connect/test/read/discover reales
- tiene validación de config, manejo estructurado de errores y tests locales útiles

No debe afirmarse como `lab-tested` o superior hasta validar contra:
- cuenta AWS real
- credenciales reales
- things / shadows reales
- políticas IAM reales
- endpoint real del tenant

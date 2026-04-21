# Catalog Taxonomy

Guía corta para entender cómo clasificar y nombrar conectores dentro de `trim-connectors`.

## Regla principal

El `connector_id` debe representar el **scope real implementado**, no una fantasía amplia del vendor/familia.

## Reglas de naming

### 1. Preferir el scope técnico real
Ejemplos:
- `factorytalk_linx` = FactoryTalk Linx vía OPC UA northbound
- `ignition_tag_historian` = wrapper historian HTTP/Web Dev, no “todo Ignition”
- `profinet` = acceso indirecto vía gateway northbound, no stack PROFINET universal
- `mitsubishi_melsec` = MC Protocol para MELSEC Ethernet scope implementado

### 2. Evitar ids demasiado amplios si el scope es más estrecho
No usar un nombre que sugiera “todo el producto” si el conector solo cubre una surface concreta.

### 3. Documentar alias históricos en README/docs, no en el `connector_id`

## Categorías principales
- `ot`
- `plc`
- `scada`
- `mes`
- `erp`
- `crm`
- `cmms`
- `databases`
- `integrations`
- `iot`

## Domains
`domains` describe dónde aporta valor el conector, no su categoría de carpeta.

Ejemplos:
- `production`
- `maintenance`
- `quality`
- `energy`
- `traceability`
- `laboratory`
- `messaging`
- `events`

## Compatibilidad
Si el scope depende de gateway/surface/tenant/vendor deployment, eso debe quedar explícito en `notes` y `compatibility_status`.

## Vocabulario recomendado para `compatibility_status`
Usar un conjunto corto y consistente:
- `unknown` → backlog/modelado/sin validación relevante
- `high` → fuerte localmente y con baja incertidumbre estructural relativa
- `medium-high` → fuerte localmente pero con algo más de dependencia del deployment
- `medium` → usable localmente pero con mayor dependencia del entorno real
- `probable` → camino técnico razonable, pendiente de más evidencia real
- `guarded` → funcional pero con caveat importante de runtime/dependencia/upstream
- `gateway-only` → acceso indirecto vía gateway/surface northbound
- `local-ready` → implementación local fuerte y lista para fase real
- `deployment-dependent` → el valor depende fuertemente del deployment real/wrapper/surface del cliente
- `local_validated_remote_pending` → fuerte localmente y con la validación real remota todavía pendiente

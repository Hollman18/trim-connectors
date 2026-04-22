# License Policy

Política inicial de licencias para `trim-connectors`.

## Objetivo
Reducir riesgo legal y operativo al elegir librerías/SDKs para conectores industriales y enterprise.

## Licencias preferidas
Aprobación por defecto:
- MIT
- Apache-2.0
- BSD-2-Clause / BSD-3-Clause

## Licencias que requieren revisión explícita
- LGPL
- MPL / EPL / licencias duales ambiguas
- licencias con excepciones difíciles de interpretar
- paquetes sin licencia clara en metadato principal

## Casos especiales
### SDKs propietarios
Se permiten solo si:
- el conector lo necesita realmente
- el SDK no se redistribuye indebidamente dentro del repo
- el README y manifest lo dejan explícito
- el conector queda marcado con caveat o review si aplica

## Estados permitidos en manifests
- `approved`
- `review`
- `blocked`
- `approved-with-caveat`

## Reglas operativas
1. No promover a `production-ready` un conector sin revisión suficiente de su librería/SDK principal.
2. Si la licencia es ambigua o no aparece clara, usar `review`.
3. Si la licencia contradice la política del repo y no hay excepción aprobada, usar `blocked`.
4. Si la librería es aceptable pero depende de SDK externo propietario, usar `approved-with-caveat`.

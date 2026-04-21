# Readiness for Real Environments

Guía operativa para pasar `trim-connectors` de hardening local a validación real con el menor desorden posible.

## Objetivo

Concentrar la deuda restante en lo único que no puede resolverse localmente:
- sistemas reales
- credenciales reales
- permisos reales
- redes/certificados reales
- validación lab/campo

## Qué debe estar resuelto antes de salir a campo

### 1. Conector localmente cerrado
Debe cumplir al menos:
- implementación funcional
- docs por conector
- manifest coherente
- tests locales mínimos útiles
- error handling razonable
- logging estructurado con sanitización
- `dry_run` cuando tenga sentido

### 2. Catálogo consistente
- `MANIFESTS_OK`
- `DOCS_COVERAGE_OK`
- registry consistente
- naming y scope claros

### 3. Claim honesto
El conector no debe venderse más allá de su evidencia.

## Matriz operativa mínima por conector

Para cada conector que vaya a validación real conviene capturar:
- `connector_id`
- categoría
- estado local actual
- entorno real objetivo
- prerequisitos de red
- prerequisitos de auth
- prerequisitos de permisos
- prerequisitos de datos/tags/objects
- dependencia de librería/driver externo
- dificultad esperada (`baja`, `media`, `alta`)
- resultado esperado mínimo de smoke test

## Clasificación sugerida de prioridad

### Prioridad A — validar primero
Conectores con alta reusabilidad comercial y baja/mediana incertidumbre estructural.

Ejemplos típicos:
- `mssql`
- `mysql_mariadb`
- `oracle_database`
- `rabbitmq`
- `sftp`
- `rest_api`
- `postgresql`

### Prioridad B — validar después
Conectores muy valiosos pero con mayor dependencia del deployment real.

Ejemplos típicos:
- `ignition_tag_historian`
- `sepasoft_mes`
- `aveva_mes`
- `factorytalk_linx`
- `beckhoff_ads`
- `iec61850`
- `dlms_cosem`

### Prioridad C — validar por oportunidad específica
Conectores más dependientes de hardware, gateway o contexto puntual.

## Evidencia mínima a guardar por prueba real

Para cada validación real, guardar al menos:
- fecha
- conector
- entorno/versiones
- auth usada
- operaciones probadas
- payload/resumen de éxito
- errores observados
- limitaciones detectadas
- decisión:
  - sigue en `implemented-locally-hardened`
  - sube a `lab-tested`
  - sube a `field-tested`
  - requiere corrección

## Resultado esperado de un smoke test real

Un smoke test real debe probar al menos:
1. `connect`
2. `test`
3. una `read` mínima útil
4. una `discover` mínima si aplica
5. comportamiento razonable ante un error simple o credencial equivocada

## Recomendación operativa

No salir a validar los 70 conectores a la vez.

Orden recomendado:
1. Top 10 por valor comercial + facilidad de validación
2. Top 10 por valor OT estratégico
3. Verticales especiales (energía, lab, trazabilidad)

## Regla de promoción

No promover un conector por intuición.

### `lab-tested`
Requiere evidencia guardada de validación en entorno controlado.

### `field-tested`
Requiere evidencia guardada de entorno real/planta/cliente.

### `production-ready`
Requiere evidencia técnica + operativa + compliance suficientemente sólida.

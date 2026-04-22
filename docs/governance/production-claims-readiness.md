# Production Claims Readiness

Guía para preparar `trim-connectors` hacia claims serios de uso en producción, especialmente en clientes enterprise o multinacionales.

## Principio base

Un conector **no** debe promocionarse a `production-ready` solo porque:
- compila,
- pasa tests locales,
- tiene docs aceptables,
- o fue implementado a fondo en local.

La implementación local fuerte es un prerrequisito, no la evidencia final.

## Qué significa estar "listo para claims"

Un conector está listo para sostener claims serios de producción solo cuando existen, como mínimo:

1. **Evidencia técnica real**
   - conexión exitosa a un sistema real o lab realista
   - lectura útil y repetible
   - autenticación real validada
   - comportamiento razonable ante errores reales

2. **Evidencia operativa**
   - claridad de límites de alcance
   - timeouts/retries razonables
   - logging suficiente sin exponer secretos
   - dependencias y runtime claramente documentados

3. **Evidencia de compliance mínima**
   - `license_status` revisado y documentado
   - caveats propietarios explicitados
   - dependencias opcionales o restringidas claramente señaladas

4. **Evidencia de entorno**
   - versiones reales probadas
   - topología/red/TLS/certificados entendidos
   - permisos/roles/scopes reales confirmados

## Escalera honesta de promoción

### implemented-locally / implemented-locally-hardened
- implementación local fuerte
- deuda restante concentrada en entorno real
- **no habilita claims de producción**

### lab-tested
Requiere evidencia documentada de:
- sistema real o simulador serio
- autenticación real o equivalente
- lecturas útiles
- límites observados en práctica

### field-tested
Requiere evidencia documentada de:
- validación en cliente, planta o entorno real equivalente
- comportamiento útil en condiciones no puramente controladas
- confirmación de compatibilidad real con ese deployment

### production-ready
Requiere, además de lo anterior:
- estabilidad razonable demostrada
- licencias/dependencias revisadas
- documentación fuerte
- alcance claro
- ausencia de deuda crítica conocida para el uso objetivo

## Qué sí puede decirse hoy de una ola local fuerte

Cuando una ola está bien cerrada localmente, sí es válido decir:
- "implementado localmente de forma seria"
- "listo para fase lab / piloto controlado"
- "la deuda restante principal está en validación real"
- "no se detecta deuda fuerte de código local"

## Qué no debe decirse todavía

Mientras falte validación real suficiente, evitar frases como:
- "production-ready" (sin evidencia)
- "validado para entornos multinacionales" (sin evidencia)
- "listo para operación sostenida" (sin evidencia)
- "compatible de forma garantizada" (sin prueba real)

## Aplicación práctica a OLA 3B

A fecha de esta guía:
- `sap_hana`, `mes_critical_manufacturing`, `emerson_deltav`, `aveva_system_platform` y `opcua`
  pueden presentarse como **implementados localmente con seriedad** y **aptos para fase lab / piloto controlado**.
- No deben promocionarse todavía a claims plenos de producción multinacional sin:
  - validación real,
  - review de licencias/compliance donde falte,
  - evidencia documentada de despliegue o lab.

## Recomendación operativa

Para acercarse a claims reales:
1. cerrar `license_status` donde siga en `review`
2. documentar matriz de versiones y topologías probadas
3. ejecutar fase `lab-tested` por prioridad
4. promover a `field-tested` solo con evidencia documentada
5. usar `production-ready` únicamente con umbral explícito y trazable

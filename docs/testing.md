# Testing

Base de pruebas del repositorio y guía mínima de interpretación.

## Cobertura actual
Hoy el repo ya incluye:
- tests unitarios de `schema.py`
- tests unitarios de `retry.py`
- tests unitarios de `base_connector.py`
- tests de contrato de registry/manifests
- tests de cobertura docs/manifests
- tests unitarios útiles para numerosos conectores individuales

## Cómo correr la suite global
```bash
cd /root/trim-connectors
PYTHONPATH=/root/trim-connectors python3 -m unittest discover -s tests -v
```

## Checks rápidos adicionales
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/validate_manifests.py
PYTHONPATH=/root/trim-connectors python3 scripts/check_docs_coverage.py
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector <id> --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/validate_schema.py --connector <id>
```

## Qué sí demuestra esta suite
- consistencia estructural del catálogo
- regresión local útil
- hardening local de varios conectores
- salud razonable del repo antes de salir a validación real

## Qué NO demuestra todavía
- integración real con sistemas externos
- pruebas de campo
- compatibilidad universal por vendor/deployment
- performance/load real
- estabilidad sostenida en producción

## Regla de interpretación
Pasar la suite local es señal fuerte de calidad del repo.
No reemplaza evidencia de `lab-tested`, `field-tested` o `production-ready`.

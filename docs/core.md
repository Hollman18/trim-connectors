# Core

`core/` contiene la base compartida del repositorio.

## Componentes
- `base_connector.py` → clase base y envelope JSON
- `schema.py` → validación del schema común
- `auth_manager.py` → resolución/redacción/validación básica de auth
- `retry.py` → retries compartidos con backoff
- `errors.py` → errores estándar del framework
- `logging.py` → logging estructurado con redacción de secretos
- `native_runner.py` → base para invocar conectores no-Python
- `registry.py` → registro inicial de conectores implementados

## Objetivo
Evitar que cada conector reinvente:
- auth
- retry
- errores
- logging
- envelope de salida
- integración futura con runtimes nativos

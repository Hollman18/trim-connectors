# REST API genérico

## Qué es
Conector Trim para APIs REST genéricas con foco real en uso enterprise: autenticación configurable, payloads flexibles, paginación, manejo de errores HTTP y respuestas no JSON.

## Librería recomendada
- requests

## Tipo de autenticación
El manifest sigue marcando `apikey`, pero la implementación soporta:
- none
- apikey en header o query string
- bearer/token
- basic auth
- oauth2 client credentials
- custom_header

## Capacidades principales
- método HTTP configurable
- headers personalizados y parámetros por defecto
- resolución de `env:VAR` también dentro de `headers`, `default_params`, `token_headers` y `token_data`
- request payloads en JSON, form, raw body o body en base64, con validación para evitar modos de body ambiguos
- paginación por link header, next URL, cursor, page o offset/limit
- retries coherentes con el core para fallos transitorios
- mapeo estructurado de errores 401/403/404/409/422/429/5xx
- parseo de respuestas JSON, texto y binario
- `read(..., dry_run=True)` devuelve preview de request con secretos redactados
- `test()` con healthcheck opcional
- `discover()` con `openapi_path` o `discovery_path`, y resumen útil de OpenAPI cuando aplica
- `profiles` opcionales para encapsular requests reutilizables por endpoint o caso de uso

## Requisitos de red y permisos
- acceso de red al sistema destino
- puertos correctos abiertos
- credenciales o permisos mínimos de lectura
- si se usa OAuth2, reachability al `token_url`

## Configuración mínima
Ver `connectors/integrations/rest_api/config.json`.

## Configuración útil típica
```json
{
  "base_url": "https://api.example.com",
  "auth_mode": "apikey",
  "api_key": "env:EXAMPLE_API_KEY",
  "api_key_name": "X-API-Key",
  "headers": {
    "Accept": "application/json"
  },
  "pagination": {
    "strategy": "cursor",
    "cursor_path": "meta.next_cursor",
    "cursor_param": "cursor",
    "max_pages": 10
  },
  "profiles": {
    "assets": {
      "path": "/v1/assets",
      "method": "GET",
      "record_path": "data.items"
    }
  },
  "healthcheck_path": "/health"
}
```

## Ejemplo de uso desde OpenClaw
```bash
PYTHONPATH=/root/trim-connectors python3 scripts/test_connector.py --connector rest_api --dry-run
PYTHONPATH=/root/trim-connectors python3 scripts/validate_schema.py --connector rest_api
python3 -m unittest tests.unit.test_rest_api
```

## JSON esperado
Devuelve el schema común con `connector`, `status`, `source`, `timestamp`, `data`, `elapsed_seconds`, `error`.

## Errores comunes
- `config_error`: configuración inconsistente o path inválido
- `auth_error`: 401/403 o auth incompleta
- `read_error`: parseo inválido o recurso no encontrado
- `rate_limit`: HTTP 429
- `transient_connection_error`: 5xx, timeout o indisponibilidad temporal
- `permanent_connection_error`: 4xx no recuperables

## Descubrimiento y perfiles
- `discover()` puede devolver profiles configurados aunque no haya llamada remota todavía.
- Si `openapi_path` o `discovery_path` apunta a un documento OpenAPI/Swagger válido, resume título, versión, esquemas de auth y preview de endpoints.
- Los `profiles` sirven para encapsular requests reutilizables y luego sobreescribir `params`, `headers`, `pagination`, etc. desde cada `read()`.

## Semántica runtime-facing relevante
- `read()` preserva `record_count`, `pages_fetched`, `visited_urls`, `request_url` y metadata útil del último payload normalizado (`count`, `next`, `next_cursor`, etc.) para que el runtime superior pueda mapear o depurar sin rearmar contexto.
- `dry_run` sigue devolviendo preview sanitizada de request, no una ejecución falsa.
- `discover()` resume OpenAPI/Swagger cuando existe, pero no inventa semántica de negocio ni validación de campos.

## Estado honesto
La base ya no es un simple scaffold: quedó endurecida y cubierta con tests unitarios locales sobre auth, paginación, respuestas JSON/texto/binario, mapping de errores HTTP, flujo OAuth2 client credentials, metadata runtime-facing y cierre local de discover/profiles. Aun así, no debe venderse como `field-tested` ni `production-ready` sin validación real contra la API objetivo, porque cada proveedor tiene contratos y edge cases propios.

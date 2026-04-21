# siemens_wincc

- Category: scada
- Status: implemented-v2
- Runtime: python
- Transport: OPC UA
- Recommended library: asyncua

## Qué cubre realmente
Este conector **no intenta cubrir todas las familias WinCC con APIs propietarias**. La cobertura implementada es:

- **SIMATIC WinCC Unified / PC Runtime** cuando expone un endpoint **OPC UA**
- **SIMATIC WinCC Professional / Runtime Advanced** cuando el proyecto/instalación ofrece acceso OPC UA directo o a través de la capa/gateway Siemens correspondiente
- lectura de tags
- prueba de conectividad
- descubrimiento de namespace/nodos OPC UA

## Qué queda explícitamente fuera
- APIs propietarias/nativas de **WinCC OA**
- acceso directo a archives / historian propietarios de WinCC
- scripting interno JavaScript/VBS del runtime WinCC
- escritura de tags / comandos de control
- validación de compatibilidad exacta por versión/licencia Siemens sin entorno real

## Decisión de runtime
Se eligió **Python + asyncua** porque:
- el repo es Python-first
- asyncua ya encaja con el stack OT existente del repositorio
- permite implementar localmente connect/test/read/discover con buena portabilidad
- evita bloquear el conector en un SDK .NET/Windows-only que aquí no podemos validar localmente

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
  "security_mode": "none",
  "security_policy": "None",
  "discover_max_depth": 2,
  "discover_max_nodes": 50,
  "read_max_nodes": 25
}
```

## Seguridad OPC UA
Si el servidor exige seguridad OPC UA:

```json
{
  "endpoint": "opc.tcp://wincc.local:4840",
  "security_mode": "sign",
  "security_policy": "Basic256Sha256",
  "certificate": "/path/client-cert.der",
  "private_key": "/path/client-key.pem"
}
```

## Operaciones soportadas
### connect(config)
- normaliza `endpoint` desde `host` + `port` si hace falta
- resuelve secretos vía `env:`
- configura usuario/password opcionales
- soporta `dry_run`
- aplica retries del core

### test()
- verifica sesión activa
- intenta leer namespaces y el nodo `Objects`
- devuelve metadata útil de sesión

### read(query)
Soporta:
- `node_id`
- `node_ids`
- `max_nodes`
- `dry_run`

Ejemplo:
```json
{
  "node_ids": ["ns=3;s=Motor1.Speed", "ns=3;s=Motor1.State"]
}
```

### discover()
- recorre el árbol OPC UA desde `Objects`
- controlado por `discover_max_depth`
- limitado por `discover_max_nodes`

## Errores y límites
- si no hay conexión devuelve error estructurado, nunca crash crudo
- si algunos nodos fallan devuelve `partial`
- valida límites de lectura y discovery
- exige certificado+clave cuando la seguridad OPC UA está habilitada

## Qué hay que validar en entorno real
- endpoint OPC UA real expuesto por la edición concreta de WinCC
- credenciales reales
- política de seguridad/certificados reales
- namespace real y `node_id` de tags reales
- diferencias exactas entre WinCC Unified vs Professional según licencia y versión

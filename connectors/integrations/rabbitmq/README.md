# rabbitmq

- Category: integrations
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: pika

## Why this implementation
This connector uses **Python + pika** for the real AMQP 0-9-1 path because that is the most realistic fit for this repository's Python connector architecture and RabbitMQ's primary protocol surface.

For topology discovery, it can optionally use the **RabbitMQ Management HTTP API** when enabled. That split is intentional:

- AMQP is the right path for `connect`, `test`, and bounded `read`
- the management API is the right path for richer `discover` of queues, exchanges, and bindings
- discovery still degrades gracefully when the management plugin is unavailable

## What it supports locally
- `connect`
  - AMQP TCP/AMQPS connection via `pika.BlockingConnection`
  - passive queue existence check
  - passive exchange existence check
  - optional management overview check
  - dry-run mode
- `test`
  - connectivity summary
  - passive queue verification when configured
  - passive exchange verification when configured
  - optional management overview sample
- `read`
  - `get`: bounded `basic_get` reads from a queue
  - `queue`: passive queue metadata sample
  - `exchange`: passive exchange metadata sample
  - payload decoding: `auto`, `utf8`, `json`, `base64`, `hex`
- `discover`
  - queues
  - exchanges
  - bindings
  - config-based fallback discovery when management API is not enabled

## What it does not claim
- no publisher/write workflow
- no topology mutation (create/delete/bind)
- no streaming consumer loop / push subscription worker
- no quorum queue / stream / federation specific guarantees beyond generic metadata exposure
- no production validation without a real broker, real credentials, real vhosts/queues/exchanges and real TLS/ACL checks

## Runtime decision
Chosen runtime: **Python**.

Chosen library for AMQP: **pika**.

Why:
- native Python fit for this repo
- standard RabbitMQ client for AMQP 0-9-1 use cases
- enough for connection validation, passive declares and bounded queue reads
- avoids inventing a fake abstraction or adding a separate service runtime

Chosen library for management API: **standard library `urllib`**.

Why:
- keeps dependencies lighter
- sufficient for optional authenticated JSON discovery calls
- avoids adding `requests` only for simple GETs

## Minimal config
```json
{
  "connector_id": "rabbitmq",
  "host": "rabbitmq.internal",
  "port": 5672,
  "username": "trim_reader",
  "password": "env:RABBITMQ_PASSWORD",
  "vhost": "/",
  "queue": "factory.events",
  "connect_check": "queue"
}
```

## AMQPS example
```json
{
  "connector_id": "rabbitmq",
  "host": "rabbitmq.example.com",
  "port": 5671,
  "username": "trim_reader",
  "password": "env:RABBITMQ_PASSWORD",
  "vhost": "/prod",
  "queue": "factory.events",
  "ssl": true,
  "verify_ssl": true,
  "ssl_ca_file": "/etc/ssl/certs/ca-certificates.crt",
  "connect_check": "queue"
}
```

## Management API discovery example
```json
{
  "connector_id": "rabbitmq",
  "host": "rabbitmq.internal",
  "username": "trim_reader",
  "password": "env:RABBITMQ_PASSWORD",
  "vhost": "/",
  "enable_management_api": true,
  "management_host": "rabbitmq.internal",
  "management_port": 15672,
  "management_username": "trim_admin",
  "management_password": "env:RABBITMQ_MGMT_PASSWORD",
  "connect_check": "management_overview"
}
```

## Read examples
### Read messages with `basic_get`
```json
{
  "mode": "get",
  "queue": "factory.events",
  "max_messages": 5,
  "auto_ack": false,
  "requeue_on_nack": true,
  "payload_encoding": "auto"
}
```

With `auto_ack=false`, this connector samples messages and then releases them back to the broker via `basic_nack`/`basic_reject` according to `requeue_on_nack`.

### Inspect queue metadata
```json
{
  "mode": "queue",
  "queue": "factory.events"
}
```

### Inspect exchange metadata
```json
{
  "mode": "exchange",
  "exchange": "factory.direct",
  "exchange_type": "direct"
}
```

## Honest remaining debt
Only real-environment work remains:
- broker reachability
- real credentials
- real vhost / queue / exchange names
- real TLS CA/client cert validation paths
- real permission/ACL behavior

Locally, the connector is implemented to the repo's current hardened standard.

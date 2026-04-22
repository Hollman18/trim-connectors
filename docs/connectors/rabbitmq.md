# rabbitmq

- Category: integrations
- Runtime: python
- Auth: credentials
- Recommended library/SDK: pika
- License status: review
- Status: implemented-v2-hardened

## Runtime decision
Chosen runtime: **Python**.

Chosen AMQP library: **pika**.

Why:
- direct fit for the repo's Python connector architecture
- realistic AMQP 0-9-1 client for RabbitMQ
- enough to support local `connect`, `test`, and bounded `read` without inventing fake behavior
- passive declarations let us validate queues/exchanges safely without mutating topology

Chosen management API client: **Python standard library `urllib`**.

Why:
- enough for authenticated JSON GET requests against the RabbitMQ management plugin
- avoids extra dependency weight for a narrow optional discovery path

## Integration strategy investigated
Most realistic split for this repo:
- **AMQP 0-9-1 client** for connection validation and queue reads
- **Management HTTP API optional** for richer discovery only

This is more realistic than trying to do everything through the management API, because message access belongs on AMQP, while topology enumeration is much easier through the management endpoints.

## Implemented scope
### connect
- host/port/vhost normalization
- username/password auth
- AMQP TCP and AMQPS support
- optional TLS CA/client-cert inputs
- connect checks:
  - `none`
  - `queue`
  - `exchange`
  - `management_overview`
- dry-run mode

### test
- connectivity summary
- passive queue validation when configured
- passive exchange validation when configured
- optional management overview sample

### read
Supported modes:
- `get`
- `queue`
- `exchange`

`get` supports:
- bounded `basic_get` reads
- `max_messages`
- `auto_ack`
- `requeue_on_nack`
- payload decoding: `auto`, `utf8`, `json`, `base64`, `hex`
- structured extraction of headers and message properties
- when `auto_ack=false`, sampled messages are explicitly released with `basic_nack`/`basic_reject` using `requeue_on_nack` so reads do not leave deliveries hanging unacked

### discover
When management API is enabled:
- queues
- exchanges
- bindings

When management API is not enabled:
- config-backed queue/exchange hints
- passive queue metadata when queue is configured
- routing-key hints

## Error handling and resilience
- structured config/auth/read/discovery errors
- retry policy wired through shared retry helper
- TCP preflight before AMQP connection attempt
- TLS validation options for AMQPS and management HTTPS
- sanitized logging for passwords/secrets
- clean disconnect handling

## Configuration highlights
Important config fields:
- `host`
- `port`
- `username`
- `password`
- `vhost`
- `queue`
- `exchange`
- `exchange_type`
- `ssl`
- `verify_ssl`
- `ssl_ca_file`
- `ssl_cert_file`
- `ssl_key_file`
- `connect_check`
- `enable_management_api`
- `management_host`
- `management_port`
- `management_username`
- `management_password`
- `management_verify_ssl`
- `read_max_messages`
- `payload_encoding`
- `discover_max_items`
- `dry_run`

See:
- `connectors/integrations/rabbitmq/config.json`
- `manifests/rabbitmq.json`
- `connectors/integrations/rabbitmq/README.md`

## What is intentionally not covered yet
Pending only on real environment validation:
- real broker reachability
- real credentials and broker users
- real vhosts, queues, exchanges and bindings
- real TLS trust chains and client certificates
- real permissions / ACL behavior

Not in scope for this connector version:
- publishing messages
- queue/exchange creation or deletion
- binding creation or deletion
- long-lived event consumer worker semantics
- advanced RabbitMQ features such as streams, federation, shovel, quorum tuning, or policy administration

## Maturity note
Local maturity is **implemented-v2-hardened**.
That means the connector is fully implemented for local code/test confidence, but it still needs real-broker validation before claiming a higher maturity tier.

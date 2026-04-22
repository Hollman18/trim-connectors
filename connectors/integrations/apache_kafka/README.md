# apache_kafka

- Category: integrations
- Status: implemented-v2-hardened
- Auth: credentials
- Recommended library: confluent-kafka

## Why this implementation
This connector uses **Python + confluent-kafka** (librdkafka bindings) because it is the most realistic fit for this repo's local-first connector model:

- mature Kafka Admin + Consumer support
- real metadata discovery via `list_topics`
- real message reads via `Consumer.poll`
- partition watermark inspection via `get_watermark_offsets`
- strong production parity without requiring a running JVM in the connector runtime

`kafka-python` was considered, but `confluent-kafka` is the stronger choice here for operational realism and cluster compatibility.

## What it supports locally
- `connect`
  - bootstrap metadata check
  - topic existence check
  - optional consumer-path validation
- bootstrap TCP preflight before Admin/Consumer calls, so obvious host/port failures surface earlier and more consistently
  - PLAINTEXT / SSL / SASL_PLAINTEXT / SASL_SSL config normalization
- `test`
  - cluster metadata
  - topic metadata when configured
  - sample partition watermark offsets when consumer is enabled
- `read`
  - `consume`: sample messages from a topic
  - `topic_metadata`: fetch topic structure only
  - `partition_offsets`: fetch low/high watermarks
- `discover`
  - brokers
  - topics
  - partitions
  - configured group hint
- `data_encoding`
- `test_partition_sample_limit`
- `dry_run`
  - safe local validation without cluster access

## What it does not claim
- no topic creation/deletion
- no producer/write path
- no schema registry integration
- no Kafka Connect API management
- no consumer group lag/commit administration beyond local read sampling
- no guarantees without a real cluster, real ACLs and real topics

## Minimal config
```json
{
  "connector_id": "apache_kafka",
  "bootstrap_servers": "broker1:9092,broker2:9092",
  "topic": "factory.events",
  "group_id": "trim-apache-kafka",
  "security_protocol": "PLAINTEXT"
}
```

## SASL example
```json
{
  "connector_id": "apache_kafka",
  "bootstrap_servers": "kafka.example.com:9093",
  "topic": "factory.events",
  "security_protocol": "SASL_SSL",
  "sasl_mechanism": "SCRAM-SHA-512",
  "sasl_username": "trim_reader",
  "sasl_password": "env:KAFKA_PASSWORD",
  "ssl_ca_location": "/etc/ssl/certs/ca-certificates.crt"
}
```

## Read examples
### Consume messages
```json
{
  "mode": "consume",
  "topic": "factory.events",
  "partition": 0,
  "offset": 42,
  "max_messages": 5,
  "read_timeout_seconds": 10,
  "poll_timeout_seconds": 1,
  "data_encoding": "auto"
}
```

Note: `offset` is only valid when `partition` is also specified. Partition EOF events observed during bounded sampling are skipped and counted in read metadata instead of failing the read.

### Topic metadata
```json
{
  "mode": "topic_metadata",
  "topic": "factory.events"
}
```

### Partition watermarks
```json
{
  "mode": "partition_offsets",
  "topic": "factory.events"
}
```

## Notes
This connector returns the common JSON schema and is hardened to fail cleanly on config, auth and network issues. The only expected remaining debt after local implementation is real environment validation against an actual Kafka cluster.
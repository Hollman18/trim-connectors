# apache_kafka

- Category: integrations
- Runtime: python
- Auth: credentials
- Recommended library/SDK: confluent-kafka
- License status: review
- Status: implemented-v2-hardened

## Runtime decision
Chosen runtime: **Python**.

Chosen library: **confluent-kafka**.

Why:
- best practical Kafka fit for this repository's Python connector architecture
- exposes both admin metadata and consumer APIs needed for `connect`, `test`, `read`, and `discover`
- maps closely to real Kafka operational behavior through `librdkafka`
- avoids inventing a fake integration or depending on a JVM runtime inside the connector itself

## Implemented scope
### connect
- bootstrap server normalization from `bootstrap_servers` or `host` + `port`
- security protocol validation: `PLAINTEXT`, `SSL`, `SASL_PLAINTEXT`, `SASL_SSL`
- SASL mechanism validation
- TLS file-path validation
- connect checks:
  - `none`
  - `cluster`
  - `topic`
  - `consumer`
- dry-run mode

### test
- connection summary
- cluster metadata sample
- topic metadata sample when a default topic is configured
- partition watermark sampling when consumer mode is enabled

### read
Supported modes:
- `consume`
- `topic_metadata`
- `partition_offsets`

`consume` supports:
- topic subscribe or direct partition assignment
- optional explicit offset
- max message limit
- timeout/poll tuning
- payload decoding: `auto`, `utf8`, `base64`, `hex`
- optional header inclusion
- simple key filter via `key_equals`

### discover
- brokers
- topics
- partitions
- configured consumer group hint
- internal-topic filtering
- result caps

## Error handling and resilience
- structured config/auth/read/discovery errors
- retry policy wired through shared core retry helper
- sanitized logging to avoid leaking passwords/secrets
- clean disconnect/consumer close
- partial read result when some data is received but requested message target is not reached before timeout
- partition EOF events during bounded consumer sampling are treated as non-fatal progress signals instead of hard read failures

## Configuration highlights
Important config fields:
- `bootstrap_servers`
- `topic`
- `group_id`
- `security_protocol`
- `sasl_mechanism`
- `sasl_username`
- `sasl_password`
- `ssl_ca_location`
- `ssl_certificate_location`
- `ssl_key_location`
- `connect_check`
- `auto_offset_reset`
- `read_timeout_seconds`
- `poll_timeout_seconds`
- `discover_max_topics`
- `discover_max_brokers`
- `discover_include_partitions`
- `discover_include_brokers`
- `include_internal_topics`
- `enable_consumer`
- `data_encoding`
- `test_partition_sample_limit`
- `dry_run`

See:
- `connectors/integrations/apache_kafka/config.json`
- `manifests/apache_kafka.json`
- `connectors/integrations/apache_kafka/README.md`

## What is intentionally not covered yet
Pending only on real environment validation:
- real cluster reachability
- real credentials/secrets
- real topics/partitions/messages
- real ACL behavior

Not in scope for this connector version:
- producing messages
- topic administration changes
- schema registry
- Kafka Connect REST management
- advanced consumer group lag/admin workflows

## Maturity note
Local maturity is **implemented-v2-hardened**.
That means the connector is fully implemented for local code/test level confidence, but it still needs real-cluster validation before claiming `lab-tested` or above.
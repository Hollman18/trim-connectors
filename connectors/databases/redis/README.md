# redis

- Category: databases
- Status: hardened for local implementation
- Auth: credentials / URL
- Recommended library: redis (`redis-py`)

## Purpose
Redis connector focused explicitly on **Redis Streams**. It is not a generic full-keyspace Redis connector. The implemented read surface is centered on stream consumption/history/metadata:
- `XREAD`
- `XRANGE`
- `XREVRANGE`
- `XINFO STREAM`
- `XINFO GROUPS`
- `XINFO CONSUMERS`

## Runtime / library decision
`redis-py` is the most reasonable choice for this repo:
- official de facto Python client for Redis
- actively maintained
- supports standalone Redis, TLS, ACL auth, URL-based config
- exposes stream commands directly with stable method names (`xread`, `xrange`, `xrevrange`, `xinfo_stream`, `xinfo_groups`, `xinfo_consumers`)
- matches the repo's Python-first architecture and existing connector patterns

## Integration approach chosen
### Connect
Use synchronous `redis.Redis` / `Redis.from_url()` and validate connectivity with `PING`.
When URL config is used, runtime source metadata is normalized from the parsed URL (host/port/db/SSL) without leaking embedded credentials back into source payloads.

### Read
Support explicit stream-oriented modes:
- `xread` for incremental consumption from one or many streams
- `xrange` for forward historical reads by ID range
- `xrevrange` for reverse historical reads by ID range
- `xinfo_stream` for stream metadata
- `xinfo_groups` for consumer-group metadata
- `xinfo_consumers` for per-group consumer metadata

### Discover
Redis has no first-class "list all streams" command. The defendible approach here is:
1. `SCAN` with configurable match patterns
2. `TYPE` each candidate key
3. keep only `stream`
4. enrich each stream with `XINFO STREAM` and `XINFO GROUPS`

That is realistic, bounded, and compatible with production Redis behavior.

## Minimal config
```json
{
  "host": "redis.internal",
  "port": 6379
}
```

## Authenticated config
```json
{
  "host": "redis.internal",
  "port": 6379,
  "db": 0,
  "username": "trim_reader",
  "password": "env:REDIS_PASSWORD"
}
```

## URL config
```json
{
  "url": "redis://trim_reader:env-password-placeholder@redis.internal:6379/0"
}
```

## Recommended production-ish config
```json
{
  "host": "redis.internal",
  "port": 6379,
  "db": 0,
  "username": "trim_reader",
  "password": "env:REDIS_PASSWORD",
  "socket_timeout": 10,
  "socket_connect_timeout": 10,
  "health_check_interval": 30,
  "retry_on_timeout": true,
  "ssl": true,
  "ssl_check_hostname": true,
  "ssl_cert_reqs": "required",
  "ssl_ca_certs": "/etc/ssl/certs/redis-ca.pem",
  "client_name": "trim-redis-streams-connector",
  "decode_responses": true,
  "stream_patterns": ["streams:*", "plant:*"],
  "discover_count": 100,
  "discover_max_streams": 50,
  "read_count": 100,
  "block_ms": 0
}
```

## Read examples
### 1. Incremental consume with XREAD
```python
payload = connector.read({
    "mode": "xread",
    "streams": ["streams:line1", "streams:line2"],
    "last_ids": ["0-0", "$"],
    "count": 100,
    "block_ms": 0
})
```

### 2. Historical forward range
```python
payload = connector.read({
    "mode": "xrange",
    "stream": "streams:line1",
    "start": "-",
    "end": "+",
    "count": 200
})
```

### 3. Reverse range
```python
payload = connector.read({
    "mode": "xrevrange",
    "stream": "streams:line1",
    "start": "+",
    "end": "-",
    "count": 50
})
```

### 4. Stream metadata
```python
payload = connector.read({
    "mode": "xinfo_stream",
    "stream": "streams:line1"
})
```

### 5. Group metadata
```python
payload = connector.read({
    "mode": "xinfo_groups",
    "stream": "streams:line1"
})
```

### 6. Consumer metadata
```python
payload = connector.read({
    "mode": "xinfo_consumers",
    "stream": "streams:line1",
    "group": "trim-readers"
})
```

## Dry run
```python
payload = connector.read({
    "mode": "xread",
    "streams": ["streams:line1"],
    "last_ids": ["0-0"],
    "dry_run": True
})
```

## Discovery output
`discover()` returns stream-level inventory with:
- stream key
- length
- radix tree metrics
- group list
- `group_count` and aggregate `consumer_count`
- last generated ID
- entries added
- first/last entry snapshot when Redis exposes them, normalized to the same `{stream,id,fields}` shape used by read results

## Error handling / retries / logging
- config validation before any network call
- structured failures instead of raw crashes
- retry wrapper from `core.retry`
- event logging through `core.logging.log_event`
- best-effort classification into auth / transient / permanent failures

## What this connector covers
- standalone Redis connectivity
- URL or host/port configuration
- ACL username/password auth when available
- TLS parameters supported by `redis-py`
- stream consumption/history/metadata operations listed above
- bounded discovery via `SCAN` + `TYPE` + `XINFO`

## What this connector does NOT cover
- Redis Cluster-specific routing guarantees
- Sentinel failover handling
- stream writes (`XADD`) or mutation operations
- consumer-group acknowledgements (`XACK`) or pending recovery workflows (`XPENDING`, `XCLAIM`, `XAUTOCLAIM`)
- non-stream Redis data types as first-class domains
- push/subscription streaming loops or long-running daemons

## Common errors
- `redis` library not installed locally
- wrong host/port/TLS settings
- ACL denies `PING`, `SCAN`, `TYPE`, `XREAD`, `XRANGE`, or `XINFO`
- wrong DB selected
- discovery patterns do not match actual stream key names
- stream/group names do not exist in target Redis

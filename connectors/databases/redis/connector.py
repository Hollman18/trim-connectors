from __future__ import annotations

import importlib
import json
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import (
    AuthError,
    ConfigError,
    DiscoverError,
    PermanentConnectionError,
    ReadError,
    TransientConnectionError,
)
from core.logging import log_event


class RedisConnector(BaseConnector):
    connector_id = "redis"
    auth_type = "credentials"
    category = "databases"

    DEFAULT_PORT = 6379
    DEFAULT_DB = 0
    DEFAULT_READ_COUNT = 100
    DEFAULT_DISCOVER_COUNT = 100
    DEFAULT_DISCOVER_MAX_STREAMS = 50
    MAX_READ_COUNT = 10000
    MAX_DISCOVER_COUNT = 10000
    MAX_DISCOVER_MAX_STREAMS = 1000
    DEFAULT_BLOCK_MS = 0
    DEFAULT_STREAM_MATCH = "*"
    SUPPORTED_READ_MODES = {"xread", "xrange", "xrevrange", "xinfo_stream", "xinfo_groups", "xinfo_consumers"}

    def __init__(self) -> None:
        super().__init__()
        self._driver_name: Optional[str] = None
        self._driver_module: Any = None
        self._connect_config: Dict[str, Any] = {}

    def _load_driver(self):
        try:
            module = importlib.import_module("redis")
            self._driver_name = "redis"
            self._driver_module = module
            return module
        except Exception as exc:
            raise ConfigError(
                "Redis Python driver not installed. Install 'redis' (redis-py).",
                details={"preferred_driver": "redis", "tried": ["redis"]},
            ) from exc

    def _parse_bool(self, value: Any, *, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "y", "on"}:
                return True
            if normalized in {"0", "false", "no", "n", "off"}:
                return False
        raise ConfigError(f"Invalid boolean value: {value!r}")

    def _parse_int(self, value: Any, *, field: str, default: int, minimum: int = 0, maximum: int = 2**31 - 1) -> int:
        parsed = default if value in (None, "") else int(value)
        if parsed < minimum or parsed > maximum:
            raise ConfigError(f"{field} must be between {minimum} and {maximum}")
        return parsed

    def _parse_non_empty_string(self, value: Any, *, field: str) -> str:
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized:
            raise ConfigError(f"{field} must not be empty")
        if any(ch in normalized for ch in ["\n", "\r", "\x00"]):
            raise ConfigError(f"{field} contains forbidden characters")
        return normalized

    def _normalize_string(self, value: Any, *, field: str, allow_empty: bool = False) -> str:
        if value in (None, ""):
            return "" if allow_empty else ""
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized and not allow_empty:
            raise ConfigError(f"{field} must not be empty")
        if any(ch in normalized for ch in ["\n", "\r", "\x00"]):
            raise ConfigError(f"{field} contains forbidden characters")
        return normalized

    def _normalize_string_list(self, value: Any, *, field: str, default: Optional[List[str]] = None) -> List[str]:
        if value in (None, ""):
            return list(default or [])
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError(f"{field} entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError(f"{field} must be a comma-separated string or list of strings")
        return items

    def _normalize_stream_ids(self, value: Any, *, count: int) -> List[str]:
        if value in (None, ""):
            return ["0-0"] * count
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
        elif isinstance(value, list):
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ConfigError("last_ids entries must be non-empty strings")
                items.append(item.strip())
        else:
            raise ConfigError("last_ids must be a comma-separated string or list of strings")
        if len(items) != count:
            raise ConfigError("last_ids length must match streams length")
        return items

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        normalized["url"] = self._normalize_string(normalized.get("url"), field="url", allow_empty=True)
        normalized["host"] = self._normalize_string(normalized.get("host"), field="host", allow_empty=True)
        normalized["port"] = self._parse_int(normalized.get("port"), field="port", default=self.DEFAULT_PORT, minimum=1, maximum=65535)
        normalized["db"] = self._parse_int(normalized.get("db"), field="db", default=self.DEFAULT_DB, minimum=0, maximum=1024)
        normalized["username"] = self._normalize_string(normalized.get("username"), field="username", allow_empty=True)
        normalized["password"] = normalized.get("password")
        normalized["socket_timeout"] = self._parse_int(normalized.get("socket_timeout") or normalized.get("timeout_seconds"), field="socket_timeout", default=self.timeout_seconds, minimum=1, maximum=300)
        normalized["socket_connect_timeout"] = self._parse_int(normalized.get("socket_connect_timeout"), field="socket_connect_timeout", default=self.timeout_seconds, minimum=1, maximum=300)
        normalized["health_check_interval"] = self._parse_int(normalized.get("health_check_interval"), field="health_check_interval", default=30, minimum=0, maximum=3600)
        normalized["retry_on_timeout"] = self._parse_bool(normalized.get("retry_on_timeout"), default=True)
        normalized["ssl"] = self._parse_bool(normalized.get("ssl"), default=False)
        normalized["ssl_check_hostname"] = self._parse_bool(normalized.get("ssl_check_hostname"), default=True)
        normalized["ssl_cert_reqs"] = self._normalize_string(normalized.get("ssl_cert_reqs") or "required", field="ssl_cert_reqs")
        normalized["ssl_ca_certs"] = self._normalize_string(normalized.get("ssl_ca_certs"), field="ssl_ca_certs", allow_empty=True)
        normalized["ssl_certfile"] = self._normalize_string(normalized.get("ssl_certfile"), field="ssl_certfile", allow_empty=True)
        normalized["ssl_keyfile"] = self._normalize_string(normalized.get("ssl_keyfile"), field="ssl_keyfile", allow_empty=True)
        normalized["client_name"] = self._normalize_string(normalized.get("client_name") or "trim-redis-streams-connector", field="client_name")
        normalized["decode_responses"] = self._parse_bool(normalized.get("decode_responses"), default=True)
        normalized["stream_patterns"] = self._normalize_string_list(normalized.get("stream_patterns") or normalized.get("discover_match"), field="stream_patterns", default=[self.DEFAULT_STREAM_MATCH])
        normalized["discover_count"] = self._parse_int(normalized.get("discover_count"), field="discover_count", default=self.DEFAULT_DISCOVER_COUNT, minimum=1, maximum=self.MAX_DISCOVER_COUNT)
        normalized["discover_max_streams"] = self._parse_int(normalized.get("discover_max_streams"), field="discover_max_streams", default=self.DEFAULT_DISCOVER_MAX_STREAMS, minimum=1, maximum=self.MAX_DISCOVER_MAX_STREAMS)
        normalized["read_count"] = self._parse_int(normalized.get("read_count"), field="read_count", default=self.DEFAULT_READ_COUNT, minimum=1, maximum=self.MAX_READ_COUNT)
        normalized["block_ms"] = self._parse_int(normalized.get("block_ms"), field="block_ms", default=self.DEFAULT_BLOCK_MS, minimum=0, maximum=3600000)
        normalized["dry_run"] = self._parse_bool(normalized.get("dry_run"), default=False)

        if normalized["url"]:
            if normalized["host"]:
                raise ConfigError("Use either url or host/port, not both")
        else:
            self.require(normalized, ["host"])

        if normalized["ssl_certfile"] and not normalized["ssl_keyfile"]:
            raise ConfigError("ssl_keyfile is required when ssl_certfile is provided")
        if normalized["ssl_keyfile"] and not normalized["ssl_certfile"]:
            raise ConfigError("ssl_certfile is required when ssl_keyfile is provided")
        if normalized["ssl"] and normalized["ssl_cert_reqs"] not in {"none", "optional", "required"}:
            raise ConfigError("ssl_cert_reqs must be one of none, optional, required")
        if normalized["ssl"] and normalized["ssl_cert_reqs"] == "required" and not normalized["ssl_ca_certs"]:
            # Allow local lab usage without CA, but only when explicitly disabled.
            pass
        return normalized

    def _connection_kwargs(self, config: Dict[str, Any]) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {
            "db": config["db"],
            "socket_timeout": config["socket_timeout"],
            "socket_connect_timeout": config["socket_connect_timeout"],
            "health_check_interval": config["health_check_interval"],
            "retry_on_timeout": config["retry_on_timeout"],
            "client_name": config["client_name"],
            "decode_responses": config["decode_responses"],
        }
        if config.get("url"):
            kwargs["url"] = config["url"]
        else:
            kwargs["host"] = config["host"]
            kwargs["port"] = config["port"]
        if config.get("username"):
            kwargs["username"] = config["username"]
        if config.get("password") not in (None, ""):
            kwargs["password"] = config["password"]
        if config.get("ssl"):
            kwargs.update(
                {
                    "ssl": True,
                    "ssl_check_hostname": config["ssl_check_hostname"],
                    "ssl_cert_reqs": config["ssl_cert_reqs"],
                }
            )
            if config.get("ssl_ca_certs"):
                kwargs["ssl_ca_certs"] = config["ssl_ca_certs"]
            if config.get("ssl_certfile"):
                kwargs["ssl_certfile"] = config["ssl_certfile"]
            if config.get("ssl_keyfile"):
                kwargs["ssl_keyfile"] = config["ssl_keyfile"]
        return kwargs

    def _classify_exception(self, exc: Exception) -> Exception:
        message = str(exc).lower()
        name = exc.__class__.__name__.lower()
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, TransientConnectionError, PermanentConnectionError)):
            return exc
        if any(marker in message for marker in [
            "invalid username-password pair",
            "authentication required",
            "wrongpass",
            "nopermission",
            "noauth",
            "acl",
            "permission",
            "unauthorized",
            "authentication",
        ]):
            return AuthError(str(exc))
        if any(marker in message for marker in [
            "timeout",
            "timed out",
            "connection refused",
            "connection reset",
            "temporarily unavailable",
            "try again",
            "loading redis is loading the dataset",
            "busy loading",
            "clusterdown",
            "masterdown",
        ]):
            return TransientConnectionError(str(exc))
        if any(marker in name for marker in ["timeout", "connectionerror", "busyloadingerror"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _decode(self, value: Any) -> Any:
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        if isinstance(value, dict):
            return {self._decode(k): self._decode(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._decode(v) for v in value]
        if isinstance(value, tuple):
            return [self._decode(v) for v in value]
        return value

    def _source_metadata(self, config: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        if config.get("url"):
            parsed = urlparse(config["url"])
            host = parsed.hostname or parsed.netloc or "redis-url"
            port = parsed.port or (6380 if parsed.scheme == "rediss" else self.DEFAULT_PORT)
            db = config.get("db", self.DEFAULT_DB)
            path = (parsed.path or "").strip("/")
            if path:
                try:
                    db = int(path.split("/")[0])
                except ValueError:
                    pass
            query = parse_qs(parsed.query or "")
            ssl_enabled = parsed.scheme == "rediss" or self._parse_bool(query.get("ssl", [config.get("ssl", False)])[0], default=False)
            return host, {
                "port": port,
                "db": db,
                "ssl": ssl_enabled,
                "mode": "streams",
                "transport": "url",
            }
        return config.get("host") or "redis-host", {
            "port": config.get("port", self.DEFAULT_PORT),
            "db": config.get("db", self.DEFAULT_DB),
            "ssl": config.get("ssl", False),
            "mode": "streams",
            "transport": "host_port",
        }

    def _normalize_entry(self, stream: str, item: Any) -> Dict[str, Any]:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ReadError("Unexpected Redis stream entry format")
        entry_id, fields = item
        normalized_fields = self._decode(fields if isinstance(fields, dict) else dict(fields))
        return {
            "stream": self._decode(stream),
            "id": self._decode(entry_id),
            "fields": normalized_fields,
        }

    def _normalize_xread_result(self, response: Any) -> List[dict]:
        records: List[dict] = []
        for stream, entries in response or []:
            for item in entries or []:
                records.append(self._normalize_entry(stream, item))
        return records

    def _normalize_range_result(self, stream: str, response: Any) -> List[dict]:
        return [self._normalize_entry(stream, item) for item in (response or [])]

    def _stream_info_record(self, stream: str, info: Dict[str, Any]) -> Dict[str, Any]:
        payload = self._decode(info)
        payload["stream"] = stream
        return payload

    def _normalize_groups(self, stream: str, groups: Sequence[Dict[str, Any]]) -> List[dict]:
        return [{"stream": stream, **self._decode(group)} for group in (groups or [])]

    def _normalize_consumers(self, stream: str, group: str, consumers: Sequence[Dict[str, Any]]) -> List[dict]:
        return [{"stream": stream, "group": group, **self._decode(consumer)} for consumer in (consumers or [])]

    def _build_client(self, driver: Any, config: Dict[str, Any]):
        kwargs = self._connection_kwargs(config)
        if "url" in kwargs:
            url = kwargs.pop("url")
            return driver.Redis.from_url(url, **kwargs)
        return driver.Redis(**kwargs)

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self._connect_config = {}
        try:
            config = self._normalize_config(config)
            source_host, source_extra = self._source_metadata(config)
            self.source(
                host=source_host,
                source_type="database",
                vendor="redis",
                extra=source_extra,
            )
            if config.get("dry_run", False):
                self.connected = True
                self._connect_config = config
                self._driver_name = None
                self._driver_module = None
                return True

            driver = self._load_driver()
            self._last_source["driver"] = self._driver_name
            log_event("info", "redis.connect.start", connector=self.connector_id, source=self._last_source)
            client, retry_meta = self.with_retry(lambda: self._build_client(driver, config))
            pong, ping_retry_meta = self.with_retry(lambda: client.ping())
            if pong is not True:
                raise PermanentConnectionError("Redis ping returned false")
            self.client = client
            self.connected = True
            self._connect_config = config
            log_event("info", "redis.connect.ok", connector=self.connector_id, source=self._last_source, retry={**retry_meta, "ping_attempts": ping_retry_meta.get("attempts", 1)})
            return True
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "redis.connect.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            self.connected = False
            self.client = None
            return False

    def _prepare_xread(self, query: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, Any]]:
        streams = self._normalize_string_list(query.get("streams") or query.get("stream"), field="streams")
        if not streams:
            raise ConfigError("streams is required for xread")
        last_ids = self._normalize_stream_ids(query.get("last_ids") or query.get("ids"), count=len(streams))
        count = self._parse_int(query.get("count"), field="count", default=self._connect_config.get("read_count", self.DEFAULT_READ_COUNT), minimum=1, maximum=self.MAX_READ_COUNT)
        block = self._parse_int(query.get("block_ms"), field="block_ms", default=self._connect_config.get("block_ms", self.DEFAULT_BLOCK_MS), minimum=0, maximum=3600000)
        return dict(zip(streams, last_ids)), {"mode": "xread", "stream_count": len(streams), "count": count, "block_ms": block}

    def _prepare_range(self, query: Dict[str, Any], *, reverse: bool = False) -> Tuple[str, str, str, int, Dict[str, Any]]:
        stream = self._parse_non_empty_string(query.get("stream"), field="stream")
        start = self._normalize_string(query.get("start") or ("+" if reverse else "-"), field="start")
        end = self._normalize_string(query.get("end") or ("-" if reverse else "+"), field="end")
        count = self._parse_int(query.get("count"), field="count", default=self._connect_config.get("read_count", self.DEFAULT_READ_COUNT), minimum=1, maximum=self.MAX_READ_COUNT)
        mode = "xrevrange" if reverse else "xrange"
        return stream, start, end, count, {"mode": mode, "stream": stream, "count": count, "start": start, "end": end}

    def _prepare_info(self, query: Dict[str, Any], *, consumers: bool = False) -> Tuple[str, Optional[str], Dict[str, Any]]:
        stream = self._parse_non_empty_string(query.get("stream"), field="stream")
        if consumers:
            group = self._parse_non_empty_string(query.get("group"), field="group")
            return stream, group, {"mode": "xinfo_consumers", "stream": stream, "group": group}
        return stream, None, {"mode": query.get("mode", "xinfo_stream"), "stream": stream}

    def _read_impl(self, query: Dict[str, Any]) -> Tuple[List[dict], Dict[str, Any]]:
        mode = str(query.get("mode") or "xread").strip().lower()
        if mode not in self.SUPPORTED_READ_MODES:
            raise ConfigError(f"Unsupported mode '{mode}'. Supported modes: {sorted(self.SUPPORTED_READ_MODES)}")

        if mode == "xread":
            streams_map, metadata = self._prepare_xread(query)
            count = metadata["count"]
            block = metadata["block_ms"]
            response = self.client.xread(streams=streams_map, count=count, block=block)
            return self._normalize_xread_result(response), metadata

        if mode == "xrange":
            stream, start, end, count, metadata = self._prepare_range(query, reverse=False)
            response = self.client.xrange(stream, min=start, max=end, count=count)
            return self._normalize_range_result(stream, response), metadata

        if mode == "xrevrange":
            stream, start, end, count, metadata = self._prepare_range(query, reverse=True)
            response = self.client.xrevrange(stream, max=start, min=end, count=count)
            return self._normalize_range_result(stream, response), metadata

        if mode == "xinfo_stream":
            stream, _, metadata = self._prepare_info(query)
            full = self._parse_bool(query.get("full"), default=False)
            count = self._parse_int(query.get("count"), field="count", default=self._connect_config.get("read_count", self.DEFAULT_READ_COUNT), minimum=1, maximum=self.MAX_READ_COUNT)
            info = self.client.xinfo_stream(stream, full=full, count=count) if full else self.client.xinfo_stream(stream)
            metadata.update({"full": full})
            if full:
                metadata["count"] = count
            return [self._stream_info_record(stream, info)], metadata

        if mode == "xinfo_groups":
            stream, _, metadata = self._prepare_info(query)
            groups = self.client.xinfo_groups(stream)
            return self._normalize_groups(stream, groups), metadata

        stream, group, metadata = self._prepare_info(query, consumers=True)
        consumers = self.client.xinfo_consumers(stream, group)
        return self._normalize_consumers(stream, group or "", consumers), metadata

    def read(self, query: dict) -> dict:
        start_ts = time.time()
        source = self._last_source or self.source(vendor="redis", source_type="database")
        try:
            mode = str(query.get("mode") or "xread").strip().lower()
            if mode not in self.SUPPORTED_READ_MODES:
                raise ConfigError(f"Unsupported mode '{mode}'. Supported modes: {sorted(self.SUPPORTED_READ_MODES)}")
            if query.get("dry_run", False) and set(query.keys()) <= {"dry_run", "mode"}:
                return self.ok(
                    source,
                    "raw",
                    [{"dry_run": True, "supported_modes": sorted(self.SUPPORTED_READ_MODES), "default_mode": "xread"}],
                    {"mode": f"{mode}_dry_run", "dry_run": True, "query_required": mode == "xread"},
                    time.time() - start_ts,
                )
            if query.get("dry_run", False):
                metadata: Dict[str, Any] = {"mode": f"{mode}_dry_run", "dry_run": True}
                if mode == "xread":
                    streams_map, dry_meta = self._prepare_xread(query)
                    metadata.update(dry_meta)
                    preview = {"operation": "xread", "streams": streams_map, "count": dry_meta["count"], "block_ms": dry_meta["block_ms"]}
                elif mode == "xrange":
                    stream, min_id, max_id, count, dry_meta = self._prepare_range(query, reverse=False)
                    metadata.update(dry_meta)
                    preview = {"operation": "xrange", "stream": stream, "start": min_id, "end": max_id, "count": count}
                elif mode == "xrevrange":
                    stream, max_id, min_id, count, dry_meta = self._prepare_range(query, reverse=True)
                    metadata.update(dry_meta)
                    preview = {"operation": "xrevrange", "stream": stream, "start": max_id, "end": min_id, "count": count}
                elif mode == "xinfo_groups":
                    stream, _, dry_meta = self._prepare_info(query)
                    metadata.update(dry_meta)
                    preview = {"operation": "xinfo_groups", "stream": stream}
                elif mode == "xinfo_consumers":
                    stream, group, dry_meta = self._prepare_info(query, consumers=True)
                    metadata.update(dry_meta)
                    preview = {"operation": "xinfo_consumers", "stream": stream, "group": group}
                else:
                    stream, _, dry_meta = self._prepare_info(query)
                    metadata.update(dry_meta)
                    preview = {"operation": "xinfo_stream", "stream": stream, "full": self._parse_bool(query.get("full"), default=False)}
                return self.ok(source, "raw", [{"dry_run": True, "preview": preview}], metadata, time.time() - start_ts)

            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start_ts, code="not_connected")

            log_event("info", "redis.read.start", connector=self.connector_id, source=source, metadata={"mode": mode})
            result, retry_meta = self.with_retry(lambda: self._read_impl(query))
            records, metadata = result
            result_metadata = {**metadata, **retry_meta, "row_count": len(records)}
            log_event("info", "redis.read.ok", connector=self.connector_id, source=source, metadata=result_metadata)
            return self.ok(source, "raw", records, result_metadata, time.time() - start_ts)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "redis.read.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(source, str(wrapped), time.time() - start_ts, code=getattr(wrapped, "code", "exception"), details=getattr(wrapped, "details", {}))

    def test(self) -> dict:
        start_ts = time.time()
        source = self._last_source or self.source(vendor="redis", source_type="database")
        try:
            if self.connected and not self.client and self._connect_config.get("dry_run", False):
                return self.ok(source, "raw", [{"test": "configured", "mode": "dry_run", "driver": self._driver_name or "dry_run"}], {"mode": "dry_run"}, time.time() - start_ts)
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start_ts, code="not_connected")

            def _run_test():
                ping = self.client.ping()
                info = self.client.info(section="server")
                return ping, self._decode(info)

            log_event("info", "redis.test.start", connector=self.connector_id, source=source)
            result, retry_meta = self.with_retry(_run_test)
            ping, info = result
            if ping is not True:
                raise ReadError("Redis ping returned false during test")
            record = {
                "ping": True,
                "redis_version": info.get("redis_version"),
                "redis_mode": info.get("redis_mode"),
                "process_id": info.get("process_id"),
                "tcp_port": info.get("tcp_port"),
            }
            log_event("info", "redis.test.ok", connector=self.connector_id, source=source, metadata=retry_meta)
            return self.ok(source, "raw", [record], retry_meta, time.time() - start_ts)
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "redis.test.error", connector=self.connector_id, source=source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return self.fail(source, str(wrapped), time.time() - start_ts, code=getattr(wrapped, "code", "exception"))

    def _stream_candidates(self) -> List[str]:
        matches = self._connect_config.get("stream_patterns") or [self.DEFAULT_STREAM_MATCH]
        scan_count = int(self._connect_config.get("discover_count", self.DEFAULT_DISCOVER_COUNT))
        max_streams = int(self._connect_config.get("discover_max_streams", self.DEFAULT_DISCOVER_MAX_STREAMS))
        found: List[str] = []
        seen = set()
        for pattern in matches:
            cursor = 0
            while True:
                cursor, keys = self.client.scan(cursor=cursor, match=pattern, count=scan_count)
                for key in keys or []:
                    decoded_key = self._decode(key)
                    if decoded_key in seen:
                        continue
                    key_type = self._decode(self.client.type(decoded_key))
                    if key_type == "stream":
                        seen.add(decoded_key)
                        found.append(decoded_key)
                        if len(found) >= max_streams:
                            return found
                if cursor in (0, "0"):
                    break
        return found

    def discover(self) -> list:
        if not self.connected or not self.client:
            return [
                {
                    "type": "stream_discovery",
                    "hint": "Connect first to enumerate Redis stream keys via SCAN + TYPE=stream, then inspect each stream with XINFO STREAM / XINFO GROUPS.",
                    "default_match": self.DEFAULT_STREAM_MATCH,
                    "default_count": self.DEFAULT_DISCOVER_COUNT,
                    "default_max_streams": self.DEFAULT_DISCOVER_MAX_STREAMS,
                }
            ]

        try:
            stream_keys = self._stream_candidates()
            items: List[dict] = []
            for stream in stream_keys:
                try:
                    info = self._decode(self.client.xinfo_stream(stream))
                    groups = self._decode(self.client.xinfo_groups(stream))
                except Exception as exc:
                    raise DiscoverError(f"Discovery failed for stream '{stream}': {exc}") from exc
                first_entry = info.get("first-entry")
                last_entry = info.get("last-entry")
                normalized_first = self._normalize_entry(stream, first_entry) if first_entry else None
                normalized_last = self._normalize_entry(stream, last_entry) if last_entry else None
                consumer_count = 0
                for group in groups:
                    try:
                        consumer_count += int(group.get("consumers", 0) or 0)
                    except Exception:
                        pass
                items.append(
                    {
                        "type": "stream",
                        "stream": stream,
                        "length": info.get("length"),
                        "radix_tree_keys": info.get("radix-tree-keys"),
                        "radix_tree_nodes": info.get("radix-tree-nodes"),
                        "groups": groups,
                        "group_count": len(groups),
                        "consumer_count": consumer_count,
                        "last_generated_id": info.get("last-generated-id"),
                        "entries_added": info.get("entries-added"),
                        "first_entry": normalized_first,
                        "last_entry": normalized_last,
                    }
                )
            log_event("info", "redis.discover.ok", connector=self.connector_id, source=self._last_source, metadata={"stream_count": len(items)})
            return items
        except Exception as exc:
            wrapped = self._classify_exception(exc)
            log_event("error", "redis.discover.error", connector=self.connector_id, source=self._last_source, error=str(wrapped), code=getattr(wrapped, "code", "exception"))
            return [
                {
                    "type": "stream_discovery",
                    "hint": "Discovery failed; verify key visibility, ACL permissions for SCAN/TYPE/XINFO, and that the configured DB actually contains stream keys.",
                    "default_match": (self._connect_config.get("stream_patterns") or [self.DEFAULT_STREAM_MATCH])[0],
                    "default_count": int(self._connect_config.get("discover_count", self.DEFAULT_DISCOVER_COUNT)),
                    "default_max_streams": int(self._connect_config.get("discover_max_streams", self.DEFAULT_DISCOVER_MAX_STREAMS)),
                    "error": str(wrapped),
                }
            ]

from __future__ import annotations

import base64
import importlib
import socket
import time
from typing import Any, Dict, List, Optional, Tuple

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
from core.retry import RetryPolicy


class ApacheKafkaConnector(BaseConnector):
    connector_id = "apache_kafka"
    auth_type = "credentials"
    category = "integrations"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_PORT = 9092
    DEFAULT_CONNECT_CHECK = "cluster"
    VALID_CONNECT_CHECKS = {"none", "cluster", "topic", "consumer"}
    VALID_SECURITY_PROTOCOLS = {"PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"}
    VALID_SASL_MECHANISMS = {"PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512", "OAUTHBEARER", "GSSAPI"}
    VALID_READ_MODES = {"consume", "topic_metadata", "partition_offsets"}
    VALID_AUTO_OFFSET_RESET = {"latest", "earliest", "error"}
    VALID_DATA_ENCODINGS = {"auto", "utf8", "base64", "hex"}

    def __init__(self) -> None:
        super().__init__()
        self._sdk: Any = None
        self._admin: Any = None
        self._consumer: Any = None
        self._config: Dict[str, Any] = {}
        self._last_connect_mode = "live"
        self._last_connect_details: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            self.disconnect()
            self._config = normalized
            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy = RetryPolicy(
                max_retries=normalized["max_retries"],
                base_delay_seconds=normalized["retry_base_delay_seconds"],
                backoff_multiplier=normalized["retry_backoff_multiplier"],
                max_delay_seconds=normalized["retry_max_delay_seconds"],
                total_time_budget_seconds=normalized["retry_total_time_budget_seconds"],
            )
            self._last_connect_mode = "dry_run" if normalized["dry_run"] else "live"
            bootstrap_servers = normalized["bootstrap_servers"]
            host_for_source = bootstrap_servers.split(",")[0].strip() if bootstrap_servers else normalized.get("host") or "unknown"
            self.source(
                host=host_for_source,
                source_type="kafka",
                vendor="apache",
                extra={
                    "bootstrap_servers": bootstrap_servers,
                    "security_protocol": normalized["security_protocol"],
                    "sasl_mechanism": normalized.get("sasl_mechanism") or None,
                    "topic": normalized.get("topic") or None,
                    "group_id": normalized["group_id"],
                    "dry_run": normalized["dry_run"],
                },
            )
            log_event(
                "info",
                "apache_kafka.connect.start",
                connector=self.connector_id,
                source=self._last_source,
                config=self._sanitize_for_log(AuthManager.redact(normalized)),
            )

            if normalized["dry_run"]:
                self.connected = True
                self._last_connect_details = {
                    "mode": "dry_run",
                    "connect_check": normalized["connect_check"],
                    "bootstrap_servers": bootstrap_servers,
                }
                log_event("info", "apache_kafka.connect.ok", connector=self.connector_id, source=self._last_source, details=self._last_connect_details)
                return True

            self._sdk = self._load_sdk()
            self._tcp_preflight_bootstrap_servers(normalized["bootstrap_servers"], normalized["metadata_timeout_seconds"])
            client_config = self._build_client_config(normalized)
            self._admin = self._sdk["AdminClient"](client_config)
            self.client = self._admin

            connect_check = normalized["connect_check"]
            if connect_check == "cluster":
                metadata, retry_meta = self.with_retry(lambda: self._admin.list_topics(timeout=normalized["metadata_timeout_seconds"]))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "cluster",
                    "cluster_id": getattr(metadata, "cluster_id", None),
                    "broker_count": len(getattr(metadata, "brokers", {}) or {}),
                    "topic_count": len(getattr(metadata, "topics", {}) or {}),
                    "retry": retry_meta,
                }
            elif connect_check == "topic":
                topic = normalized.get("topic")
                metadata, retry_meta = self.with_retry(lambda: self._admin.list_topics(topic=topic, timeout=normalized["metadata_timeout_seconds"]))
                topic_md = self._get_topic_metadata(metadata, topic)
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "topic",
                    "topic": topic,
                    "partition_count": len(getattr(topic_md, "partitions", {}) or {}),
                    "retry": retry_meta,
                }
            elif connect_check == "consumer":
                consumer = self._build_consumer(normalized)
                metadata, retry_meta = self.with_retry(lambda: consumer.list_topics(topic=normalized.get("topic") or None, timeout=normalized["metadata_timeout_seconds"]))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "consumer",
                    "topic_count": len(getattr(metadata, "topics", {}) or {}),
                    "retry": retry_meta,
                }
                self._consumer = consumer
            else:
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "none",
                    "bootstrap_servers": bootstrap_servers,
                }

            self.connected = True
            log_event("info", "apache_kafka.connect.ok", connector=self.connector_id, source=self._last_source, details=self._last_connect_details)
            return True
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "apache_kafka.connect.failed", connector=self.connector_id, source=self._last_source, error={"code": code, "message": message, "details": details})
            self.disconnect()
            self._last_connect_details = {"code": code, "message": message, "details": details}
            return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="kafka", vendor="apache")
        try:
            normalized = self._normalize_read_query(query)
            if normalized["dry_run"]:
                records = self._dry_run_records(normalized)
                return self.ok(
                    source,
                    "raw",
                    records,
                    {
                        "mode": "dry_run",
                        "operation": normalized["mode"],
                        "topic": normalized.get("topic") or None,
                        "partition": normalized.get("partition"),
                        "max_messages": normalized.get("max_messages"),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            if normalized["mode"] == "topic_metadata":
                return self._read_topic_metadata(normalized, source, start)
            if normalized["mode"] == "partition_offsets":
                return self._read_partition_offsets(normalized, source, start)
            return self._read_consume(normalized, source, start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "apache_kafka.read.failed", connector=self.connector_id, source=source, query=self._sanitize_for_log(query), error={"code": code, "message": message, "details": details})
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="kafka", vendor="apache")
        try:
            if not self.connected:
                return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")

            records: List[dict] = [{
                "test": "connectivity",
                "mode": self._last_connect_mode,
                "bootstrap_servers": self._config.get("bootstrap_servers"),
                "security_protocol": self._config.get("security_protocol"),
                "topic": self._config.get("topic") or None,
                "group_id": self._config.get("group_id") or None,
                "connect_check": self._config.get("connect_check", self.DEFAULT_CONNECT_CHECK),
            }]
            metadata: Dict[str, Any] = {
                "connected": True,
                "mode": self._last_connect_mode,
                "connect_details": self._last_connect_details,
            }

            if self._last_connect_mode == "dry_run":
                return self.ok(source, "raw", records, metadata, time.time() - start)

            cluster_md, cluster_retry = self.with_retry(lambda: self._admin.list_topics(timeout=self._config["metadata_timeout_seconds"]))
            cluster_record = {
                "test": "cluster_metadata",
                "cluster_id": getattr(cluster_md, "cluster_id", None),
                "broker_count": len(getattr(cluster_md, "brokers", {}) or {}),
                "topic_count": len(getattr(cluster_md, "topics", {}) or {}),
                "retry": cluster_retry,
            }
            records.append(cluster_record)
            metadata["cluster"] = cluster_record

            if self._config.get("topic"):
                topic_md, topic_retry = self.with_retry(lambda: self._admin.list_topics(topic=self._config["topic"], timeout=self._config["metadata_timeout_seconds"]))
                topic_record = self._topic_metadata_to_record(self._get_topic_metadata(topic_md, self._config["topic"]))
                topic_record.update({"test": "topic_metadata", "retry": topic_retry})
                records.append(topic_record)
                metadata["topic"] = topic_record
                if self._config.get("enable_consumer"):
                    consumer = self._ensure_consumer()
                    sample_offsets = []
                    topic_meta = self._get_topic_metadata(topic_md, self._config["topic"])
                    for partition_id in sorted((getattr(topic_meta, "partitions", {}) or {}).keys())[: self._config["test_partition_sample_limit"]]:
                        tp = self._topic_partition(self._config["topic"], int(partition_id))
                        lows_highs, offset_retry = self.with_retry(lambda tp=tp: consumer.get_watermark_offsets(tp, timeout=self._config["metadata_timeout_seconds"], cached=False))
                        low, high = lows_highs
                        sample_offsets.append({"partition": int(partition_id), "low": low, "high": high, "retry": offset_retry})
                    records.append({"test": "partition_offsets", "topic": self._config["topic"], "partitions": sample_offsets})
                    metadata["partition_offsets"] = sample_offsets

            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def discover(self) -> list:
        try:
            if not self.connected:
                return [{"hint": "Connect first to enumerate Kafka topics and partitions.", "type": "kafka_discovery"}]
            if self._config.get("dry_run"):
                topic = self._config.get("topic") or "demo-topic"
                return [
                    {"entity_type": "topic", "name": topic, "partition_count": 3, "internal": False},
                    {"entity_type": "partition", "topic": topic, "partition": 0, "leader": 1, "replica_count": 1},
                    {"entity_type": "group", "group_id": self._config.get("group_id", "trim-kafka-discovery")},
                ]

            self._ensure_connected()
            metadata, _retry = self.with_retry(lambda: self._admin.list_topics(timeout=self._config["metadata_timeout_seconds"]))
            max_topics = self._config["discover_max_topics"]
            include_internal = self._config["include_internal_topics"]
            include_partitions = self._config["discover_include_partitions"]
            include_brokers = self._config["discover_include_brokers"]
            out: List[dict] = []

            if include_brokers:
                for broker_id, broker in sorted((getattr(metadata, "brokers", {}) or {}).items())[: self._config["discover_max_brokers"]]:
                    out.append({
                        "entity_type": "broker",
                        "broker_id": int(broker_id),
                        "host": getattr(broker, "host", None),
                        "port": getattr(broker, "port", None),
                    })

            topics = list((getattr(metadata, "topics", {}) or {}).items())
            topics.sort(key=lambda item: item[0])
            topic_count = 0
            for topic_name, topic_md in topics:
                if getattr(topic_md, "error", None) is not None:
                    continue
                is_internal = bool(getattr(topic_md, "internal", False))
                if is_internal and not include_internal:
                    continue
                if topic_count >= max_topics:
                    break
                topic_count += 1
                out.append(self._topic_metadata_to_record(topic_md))
                if include_partitions:
                    for partition_id, partition_md in sorted((getattr(topic_md, "partitions", {}) or {}).items()):
                        out.append(self._partition_metadata_to_record(topic_name, int(partition_id), partition_md))
            if self._config.get("group_id"):
                out.append({"entity_type": "group", "group_id": self._config["group_id"], "source": "config"})
            return out
        except Exception as exc:
            log_event("error", "apache_kafka.discover.failed", connector=self.connector_id, error=str(exc), source=self._last_source)
            raise DiscoverError(str(exc), details={"source": self._last_source})

    def disconnect(self) -> None:
        if self._consumer is not None:
            try:
                self._consumer.close()
            except Exception:
                pass
        self._consumer = None
        self._admin = None
        self._sdk = None
        self._config = {}
        self._last_connect_mode = "live"
        self._last_connect_details = {}
        super().disconnect()

    def _read_topic_metadata(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        metadata, retry_meta = self.with_retry(lambda: self._admin.list_topics(topic=query["topic"], timeout=self._config["metadata_timeout_seconds"]))
        topic_md = self._get_topic_metadata(metadata, query["topic"])
        return self.ok(
            source,
            "raw",
            [self._topic_metadata_to_record(topic_md)],
            {"operation": "topic_metadata", "topic": query["topic"], "retry": retry_meta},
            time.time() - start,
        )

    def _read_partition_offsets(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        consumer = self._ensure_consumer()
        records: List[dict] = []
        if query["partition"] is not None:
            partitions = [query["partition"]]
        else:
            topic_md, _meta = self.with_retry(lambda: self._admin.list_topics(topic=query["topic"], timeout=self._config["metadata_timeout_seconds"]))
            partitions = sorted((self._get_topic_metadata(topic_md, query["topic"]).partitions or {}).keys())
        for partition_id in partitions:
            tp = self._topic_partition(query["topic"], int(partition_id))
            (low, high), retry_meta = self.with_retry(lambda tp=tp: consumer.get_watermark_offsets(tp, timeout=query["metadata_timeout_seconds"], cached=False))
            records.append({
                "topic": query["topic"],
                "partition": int(partition_id),
                "low_watermark": low,
                "high_watermark": high,
                "retry": retry_meta,
            })
        return self.ok(
            source,
            "raw",
            records,
            {"operation": "partition_offsets", "topic": query["topic"], "partition_count": len(records)},
            time.time() - start,
        )

    def _read_consume(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        consumer = self._ensure_consumer()
        if query["partition"] is not None:
            tp = self._topic_partition(query["topic"], query["partition"], query["offset"])
            consumer.assign([tp])
            assignment_mode = "assign"
        else:
            consumer.subscribe([query["topic"]])
            assignment_mode = "subscribe"

        records: List[dict] = []
        filtered_out = 0
        polls = 0
        partition_eof_events = 0
        try:
            deadline = time.time() + query["read_timeout_seconds"]
            while len(records) < query["max_messages"] and time.time() < deadline:
                polls += 1
                message, retry_meta = self.with_retry(lambda: consumer.poll(query["poll_timeout_seconds"]))
                if message is None:
                    continue
                if hasattr(message, "error") and message.error() is not None:
                    error = message.error()
                    if self._is_partition_eof(error):
                        partition_eof_events += 1
                        continue
                    raise ReadError(str(error), details={"topic": query["topic"], "partition": query.get("partition")})
                record = self._message_to_record(message, query["data_encoding"], include_headers=query["include_headers"])
                if query.get("key_equals") is not None and record.get("key") != query.get("key_equals"):
                    filtered_out += 1
                    continue
                record["retry"] = retry_meta
                records.append(record)
        finally:
            try:
                if assignment_mode == "assign":
                    consumer.unassign()
                else:
                    consumer.unsubscribe()
            except Exception:
                pass

        metadata = {
            "operation": "consume",
            "topic": query["topic"],
            "partition": query.get("partition"),
            "assignment_mode": assignment_mode,
            "requested_max_messages": query["max_messages"],
            "received_messages": len(records),
            "filtered_out_messages": filtered_out,
            "polls": polls,
            "partition_eof_events": partition_eof_events,
            "group_id": self._config.get("group_id"),
        }
        if records and len(records) >= query["max_messages"]:
            return self.ok(source, "raw", records, metadata, time.time() - start)
        if records:
            return self.partial(
                source,
                "raw",
                records,
                metadata,
                time.time() - start,
                error={"code": "read_timeout", "message": "Read completed before reaching requested max_messages", "details": metadata},
            )
        return self.fail(source, "No Kafka messages received before timeout", time.time() - start, code="read_timeout", details=metadata)

    def _ensure_connected(self) -> None:
        if not self.connected or self._admin is None:
            raise PermanentConnectionError("Not connected", details={"connected": self.connected})

    def _ensure_consumer(self):
        self._ensure_connected()
        if self._consumer is None:
            if not self._config.get("enable_consumer", True):
                raise PermanentConnectionError("Kafka consumer support is disabled by config", details={"enable_consumer": False})
            self._consumer = self._build_consumer(self._config)
        return self._consumer

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        normalized = dict(AuthManager.resolve_config(config or {}))
        normalized["host"] = self._normalize_string(normalized.get("host"), field="host", allow_empty=True)
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_PORT), field="port", minimum=1, maximum=65535)
        bootstrap_servers = normalized.get("bootstrap_servers") or normalized.get("brokers") or normalized.get("bootstrap.servers") or ""
        if not bootstrap_servers and normalized["host"]:
            bootstrap_servers = f"{normalized['host']}:{normalized['port']}"
        normalized["bootstrap_servers"] = self._normalize_csv_hosts(bootstrap_servers)
        normalized["client_id"] = self._normalize_string(normalized.get("client_id") or "trim-apache-kafka", field="client_id")
        normalized["group_id"] = self._normalize_string(normalized.get("group_id") or "trim-apache-kafka", field="group_id")
        normalized["topic"] = self._normalize_string(normalized.get("topic"), field="topic", allow_empty=True)
        normalized["security_protocol"] = str(normalized.get("security_protocol") or "PLAINTEXT").strip().upper()
        normalized["sasl_mechanism"] = str(normalized.get("sasl_mechanism") or "").strip().upper()
        normalized["username"] = self._normalize_string(normalized.get("username"), field="username", allow_empty=True)
        normalized["password"] = normalized.get("password")
        normalized["sasl_username"] = self._normalize_string(normalized.get("sasl_username") or normalized["username"], field="sasl_username", allow_empty=True)
        normalized["sasl_password"] = normalized.get("sasl_password") if normalized.get("sasl_password") not in (None, "") else normalized.get("password")
        normalized["ssl_ca_location"] = self._normalize_string(normalized.get("ssl_ca_location") or normalized.get("ca_file"), field="ssl_ca_location", allow_empty=True)
        normalized["ssl_certificate_location"] = self._normalize_string(normalized.get("ssl_certificate_location") or normalized.get("cert_file"), field="ssl_certificate_location", allow_empty=True)
        normalized["ssl_key_location"] = self._normalize_string(normalized.get("ssl_key_location") or normalized.get("key_file"), field="ssl_key_location", allow_empty=True)
        normalized["ssl_key_password"] = normalized.get("ssl_key_password")
        normalized["connect_check"] = str(normalized.get("connect_check") or self.DEFAULT_CONNECT_CHECK).strip().lower()
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["metadata_timeout_seconds"] = self._coerce_float(normalized.get("metadata_timeout_seconds", normalized["timeout_seconds"]), field="metadata_timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["poll_timeout_seconds"] = self._coerce_float(normalized.get("poll_timeout_seconds", min(2.0, normalized["read_timeout_seconds"])), field="poll_timeout_seconds", minimum=0.01)
        normalized["session_timeout_ms"] = self._coerce_int(normalized.get("session_timeout_ms", 10000), field="session_timeout_ms", minimum=1000)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", 0.5), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", 2.0), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", 4.0), field="retry_max_delay_seconds", minimum=0.0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(normalized["metadata_timeout_seconds"], normalized["read_timeout_seconds"])), field="retry_total_time_budget_seconds", minimum=0.1)
        normalized["read_max_messages"] = self._coerce_int(normalized.get("read_max_messages", 10), field="read_max_messages", minimum=1, maximum=1000)
        normalized["discover_max_topics"] = self._coerce_int(normalized.get("discover_max_topics", 100), field="discover_max_topics", minimum=1, maximum=5000)
        normalized["discover_max_brokers"] = self._coerce_int(normalized.get("discover_max_brokers", 100), field="discover_max_brokers", minimum=1, maximum=1000)
        normalized["discover_include_partitions"] = self._coerce_bool(normalized.get("discover_include_partitions", True), field="discover_include_partitions")
        normalized["discover_include_brokers"] = self._coerce_bool(normalized.get("discover_include_brokers", True), field="discover_include_brokers")
        normalized["include_internal_topics"] = self._coerce_bool(normalized.get("include_internal_topics", False), field="include_internal_topics")
        normalized["enable_consumer"] = self._coerce_bool(normalized.get("enable_consumer", True), field="enable_consumer")
        normalized["auto_offset_reset"] = str(normalized.get("auto_offset_reset") or "earliest").strip().lower()
        normalized["data_encoding"] = str(normalized.get("data_encoding") or "auto").strip().lower()
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["test_partition_sample_limit"] = self._coerce_int(normalized.get("test_partition_sample_limit", 3), field="test_partition_sample_limit", minimum=1, maximum=100)

        if not normalized["dry_run"] and not normalized["bootstrap_servers"]:
            raise ConfigError("bootstrap_servers or host is required")
        if normalized["security_protocol"] not in self.VALID_SECURITY_PROTOCOLS:
            raise ConfigError(f"security_protocol must be one of {', '.join(sorted(self.VALID_SECURITY_PROTOCOLS))}")
        if normalized["connect_check"] not in self.VALID_CONNECT_CHECKS:
            raise ConfigError(f"connect_check must be one of {', '.join(sorted(self.VALID_CONNECT_CHECKS))}")
        if normalized["auto_offset_reset"] not in self.VALID_AUTO_OFFSET_RESET:
            raise ConfigError(f"auto_offset_reset must be one of {', '.join(sorted(self.VALID_AUTO_OFFSET_RESET))}")
        if normalized["data_encoding"] not in self.VALID_DATA_ENCODINGS:
            raise ConfigError(f"data_encoding must be one of {', '.join(sorted(self.VALID_DATA_ENCODINGS))}")
        if normalized["security_protocol"].startswith("SASL"):
            mechanism = normalized["sasl_mechanism"] or "PLAIN"
            normalized["sasl_mechanism"] = mechanism
            if mechanism not in self.VALID_SASL_MECHANISMS:
                raise ConfigError(f"sasl_mechanism must be one of {', '.join(sorted(self.VALID_SASL_MECHANISMS))}")
            if mechanism in {"PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"}:
                if not normalized["sasl_username"] or normalized.get("sasl_password") in (None, ""):
                    raise AuthError("sasl_username and sasl_password/password are required for the selected SASL mechanism")
        if normalized["security_protocol"] in {"SSL", "SASL_SSL"}:
            if normalized["ssl_certificate_location"] and not normalized["ssl_key_location"]:
                raise ConfigError("ssl_key_location is required when ssl_certificate_location is provided")
            if normalized["ssl_key_location"] and not normalized["ssl_certificate_location"]:
                raise ConfigError("ssl_certificate_location is required when ssl_key_location is provided")
        if normalized["connect_check"] == "topic" and not normalized["topic"]:
            raise ConfigError("topic is required when connect_check=topic")
        return normalized

    def _normalize_read_query(self, query: dict) -> Dict[str, Any]:
        normalized = dict(query or {})
        normalized["mode"] = str(normalized.get("mode") or ("consume" if self._config.get("enable_consumer", True) else "topic_metadata")).strip().lower()
        normalized["topic"] = self._normalize_string(normalized.get("topic") or self._config.get("topic"), field="topic", allow_empty=True)
        normalized["partition"] = self._coerce_optional_int(normalized.get("partition"), field="partition", minimum=0)
        normalized["offset"] = self._coerce_optional_int(normalized.get("offset"), field="offset")
        normalized["max_messages"] = self._coerce_int(normalized.get("max_messages", self._config.get("read_max_messages", 10)), field="max_messages", minimum=1, maximum=1000)
        normalized["metadata_timeout_seconds"] = self._coerce_float(normalized.get("metadata_timeout_seconds", self._config.get("metadata_timeout_seconds", self.timeout_seconds)), field="metadata_timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", self._config.get("read_timeout_seconds", self.timeout_seconds)), field="read_timeout_seconds", minimum=0.1)
        normalized["poll_timeout_seconds"] = self._coerce_float(normalized.get("poll_timeout_seconds", self._config.get("poll_timeout_seconds", 1.0)), field="poll_timeout_seconds", minimum=0.01)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["include_headers"] = self._coerce_bool(normalized.get("include_headers", True), field="include_headers")
        normalized["data_encoding"] = str(normalized.get("data_encoding") or self._config.get("data_encoding") or "auto").strip().lower()
        normalized["key_equals"] = None if normalized.get("key_equals") in (None, "") else str(normalized.get("key_equals"))
        if normalized["mode"] not in self.VALID_READ_MODES:
            raise ConfigError(f"mode must be one of {', '.join(sorted(self.VALID_READ_MODES))}")
        if normalized["data_encoding"] not in self.VALID_DATA_ENCODINGS:
            raise ConfigError(f"data_encoding must be one of {', '.join(sorted(self.VALID_DATA_ENCODINGS))}")
        if normalized["mode"] in {"consume", "topic_metadata", "partition_offsets"} and not normalized["topic"]:
            raise ConfigError("topic is required for the selected read mode")
        if normalized["offset"] is not None and normalized["partition"] is None:
            raise ConfigError("partition is required when offset is provided")
        return normalized

    def _tcp_preflight_bootstrap_servers(self, bootstrap_servers: str, timeout_seconds: float) -> None:
        failures = []
        for entry in [item.strip() for item in str(bootstrap_servers or "").split(",") if item.strip()]:
            try:
                host, port = self._split_bootstrap_server(entry)
                with socket.create_connection((host, port), timeout=timeout_seconds):
                    return
            except Exception as exc:
                failures.append({"server": entry, "error": str(exc)})
        raise TransientConnectionError("Kafka bootstrap TCP preflight failed", details={"bootstrap_servers": bootstrap_servers, "failures": failures})

    def _split_bootstrap_server(self, value: str) -> Tuple[str, int]:
        text = str(value).strip()
        if text.startswith("[") and "]:" in text:
            host, port_text = text[1:].split("]:", 1)
            return host, self._coerce_int(port_text, field="bootstrap_server_port", minimum=1, maximum=65535)
        if ":" not in text:
            return text, self.DEFAULT_PORT
        host, port_text = text.rsplit(":", 1)
        return host, self._coerce_int(port_text, field="bootstrap_server_port", minimum=1, maximum=65535)

    def _build_client_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        client_config: Dict[str, Any] = {
            "bootstrap.servers": config["bootstrap_servers"],
            "client.id": config["client_id"],
            "socket.timeout.ms": int(config["metadata_timeout_seconds"] * 1000),
            "request.timeout.ms": int(config["metadata_timeout_seconds"] * 1000),
            "security.protocol": config["security_protocol"],
        }
        if config["security_protocol"].startswith("SASL"):
            client_config["sasl.mechanism"] = config["sasl_mechanism"]
            if config.get("sasl_username"):
                client_config["sasl.username"] = config["sasl_username"]
            if config.get("sasl_password") not in (None, ""):
                client_config["sasl.password"] = config["sasl_password"]
        if config.get("ssl_ca_location"):
            client_config["ssl.ca.location"] = config["ssl_ca_location"]
        if config.get("ssl_certificate_location"):
            client_config["ssl.certificate.location"] = config["ssl_certificate_location"]
        if config.get("ssl_key_location"):
            client_config["ssl.key.location"] = config["ssl_key_location"]
        if config.get("ssl_key_password") not in (None, ""):
            client_config["ssl.key.password"] = config["ssl_key_password"]
        return client_config

    def _build_consumer(self, config: Dict[str, Any]):
        sdk = self._sdk or self._load_sdk()
        consumer_config = self._build_client_config(config)
        consumer_config.update(
            {
                "group.id": config["group_id"],
                "enable.auto.commit": False,
                "enable.partition.eof": True,
                "auto.offset.reset": config["auto_offset_reset"],
                "session.timeout.ms": config["session_timeout_ms"],
                "default.topic.config": {"auto.offset.reset": config["auto_offset_reset"]},
            }
        )
        return sdk["Consumer"](consumer_config)

    def _load_sdk(self) -> Dict[str, Any]:
        try:
            ck = importlib.import_module("confluent_kafka")
            admin = importlib.import_module("confluent_kafka.admin")
        except Exception as exc:  # pragma: no cover
            raise PermanentConnectionError(
                "confluent-kafka is not installed; install requirements/integrations.txt to enable apache_kafka",
                details={"error": str(exc), "preferred_driver": "confluent-kafka"},
            ) from exc
        return {
            "AdminClient": admin.AdminClient,
            "Consumer": ck.Consumer,
            "TopicPartition": ck.TopicPartition,
            "KafkaException": getattr(ck, "KafkaException", Exception),
            "KafkaError": getattr(ck, "KafkaError", None),
        }

    def _get_topic_metadata(self, metadata: Any, topic: str) -> Any:
        topics = getattr(metadata, "topics", {}) or {}
        if topic not in topics:
            raise ReadError(f"Topic not found: {topic}", details={"topic": topic})
        topic_md = topics[topic]
        if getattr(topic_md, "error", None) is not None:
            raise ReadError(str(topic_md.error), details={"topic": topic})
        return topic_md

    def _topic_metadata_to_record(self, topic_md: Any) -> Dict[str, Any]:
        partitions = getattr(topic_md, "partitions", {}) or {}
        return {
            "entity_type": "topic",
            "name": getattr(topic_md, "topic", None),
            "partition_count": len(partitions),
            "internal": bool(getattr(topic_md, "internal", False)),
            "partitions": [int(pid) for pid in sorted(partitions.keys())],
        }

    def _partition_metadata_to_record(self, topic_name: str, partition_id: int, partition_md: Any) -> Dict[str, Any]:
        return {
            "entity_type": "partition",
            "topic": topic_name,
            "partition": partition_id,
            "leader": getattr(partition_md, "leader", None),
            "replicas": list(getattr(partition_md, "replicas", []) or []),
            "isrs": list(getattr(partition_md, "isrs", []) or []),
            "error": None if getattr(partition_md, "error", None) is None else str(getattr(partition_md, "error", None)),
            "replica_count": len(list(getattr(partition_md, "replicas", []) or [])),
            "isr_count": len(list(getattr(partition_md, "isrs", []) or [])),
        }

    def _is_partition_eof(self, error: Any) -> bool:
        text = str(error or "").lower()
        return any(marker in text for marker in ["partition eof", "_partition_eof", "end of partition", "broker: no more messages"])

    def _message_to_record(self, message: Any, data_encoding: str, *, include_headers: bool) -> Dict[str, Any]:
        value = message.value() if callable(getattr(message, "value", None)) else None
        key = message.key() if callable(getattr(message, "key", None)) else None
        headers = message.headers() if callable(getattr(message, "headers", None)) else None
        return {
            "topic": message.topic() if callable(getattr(message, "topic", None)) else None,
            "partition": message.partition() if callable(getattr(message, "partition", None)) else None,
            "offset": message.offset() if callable(getattr(message, "offset", None)) else None,
            "timestamp": self._normalize_timestamp(message.timestamp() if callable(getattr(message, "timestamp", None)) else None),
            "key": self._decode_payload(key, "utf8") if key not in (None, b"") else None,
            "value": self._decode_payload(value, data_encoding),
            "value_encoding": self._effective_encoding(value or b"", data_encoding),
            "size_bytes": len(value or b""),
            "headers": self._headers_to_dict(headers) if include_headers else None,
        }

    def _headers_to_dict(self, headers: Any) -> Dict[str, Optional[str]]:
        out: Dict[str, Optional[str]] = {}
        for item in list(headers or []):
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            key, value = item
            out[str(key)] = None if value is None else self._decode_payload(value, "auto")
        return out

    def _topic_partition(self, topic: str, partition: int, offset: Optional[int] = None):
        sdk = self._sdk or self._load_sdk()
        if offset is None:
            return sdk["TopicPartition"](topic, partition)
        return sdk["TopicPartition"](topic, partition, offset)

    def _normalize_timestamp(self, timestamp_value: Any) -> Optional[str]:
        if timestamp_value in (None, ()):
            return None
        if isinstance(timestamp_value, tuple) and len(timestamp_value) == 2:
            _, timestamp_ms = timestamp_value
            if timestamp_ms in (None, -1):
                return None
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(timestamp_ms) / 1000.0))
        return str(timestamp_value)

    def _decode_payload(self, payload: Any, mode: str) -> Optional[str]:
        if payload is None:
            return None
        if isinstance(payload, str):
            return payload
        raw = bytes(payload)
        encoding = self._effective_encoding(raw, mode)
        if encoding == "utf8":
            return raw.decode("utf-8")
        if encoding == "hex":
            return raw.hex()
        return base64.b64encode(raw).decode("ascii")

    def _effective_encoding(self, payload: bytes, mode: str) -> str:
        if mode == "utf8":
            return "utf8"
        if mode == "base64":
            return "base64"
        if mode == "hex":
            return "hex"
        try:
            payload.decode("utf-8")
            return "utf8"
        except Exception:
            return "base64"

    def _dry_run_records(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        if query["mode"] == "topic_metadata":
            return [{"entity_type": "topic", "name": query["topic"], "partition_count": 3, "internal": False, "partitions": [0, 1, 2]}]
        if query["mode"] == "partition_offsets":
            partition = query["partition"] if query["partition"] is not None else 0
            return [{"topic": query["topic"], "partition": partition, "low_watermark": 0, "high_watermark": 42}]
        return [{
            "topic": query["topic"],
            "partition": query["partition"] if query["partition"] is not None else 0,
            "offset": query["offset"] if query["offset"] is not None else 12,
            "timestamp": "2026-04-20T00:00:00Z",
            "key": "dry-run-key",
            "value": "hello from apache_kafka dry-run",
            "value_encoding": "utf8",
            "size_bytes": 31,
            "headers": {"source": "dry-run"},
        }]

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            return {k: self._sanitize_for_log(v, key_name=k) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(v, key_name=key_name) for v in value]
        if any(marker in lowered for marker in ("password", "secret", "token", "sasl_password", "ssl_key_password")):
            return "***" if value not in (None, "") else value
        return value

    def _classify_exception(self, exc: Exception) -> Tuple[str, str, dict]:
        details = getattr(exc, "details", {}) or {}
        if isinstance(exc, (ConfigError, AuthError, PermanentConnectionError, TransientConnectionError, ReadError, DiscoverError)):
            return exc.code, str(exc), details

        name = exc.__class__.__name__
        message = str(exc) or name
        lowered_name = name.lower()
        lowered_message = message.lower()
        if any(marker in lowered_message for marker in ["sasl", "auth", "authentication", "credential", "acl", "permission", "unauthorized"]):
            return "auth_error", message, details
        if any(marker in lowered_message for marker in ["timed out", "transport", "connection refused", "all broker connections are down", "temporary", "leader not available", "coordinator load in progress"]):
            return "transient_connection_error", message, details
        if any(marker in lowered_message for marker in ["unknown topic", "partition", "offset out of range", "not found"]):
            return "read_error", message, details
        if any(marker in lowered_name for marker in ["timeouterror", "connectionerror"]):
            return "transient_connection_error", message, details
        return getattr(exc, "code", "exception"), message, details

    def _normalize_string(self, value: Any, *, field: str, allow_empty: bool = False) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            raise ConfigError(f"{field} must be a string")
        normalized = value.strip()
        if not normalized and not allow_empty:
            raise ConfigError(f"{field} must not be empty")
        if any(ch in normalized for ch in ["\n", "\r", "\x00"]):
            raise ConfigError(f"{field} contains forbidden characters")
        return normalized

    def _normalize_csv_hosts(self, value: Any) -> str:
        if value in (None, ""):
            return ""
        if isinstance(value, list):
            items = value
        else:
            items = str(value).split(",")
        out = []
        for item in items:
            host = str(item).strip()
            if not host:
                continue
            if any(ch in host for ch in ["\n", "\r", "\x00", " "]):
                raise ConfigError("bootstrap_servers entries must not contain spaces or control characters")
            out.append(host)
        if not out:
            return ""
        return ",".join(out)

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off"}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and parsed > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return parsed

    def _coerce_optional_int(self, value: Any, *, field: str, minimum: Optional[int] = None) -> Optional[int]:
        if value in (None, ""):
            return None
        return self._coerce_int(value, field=field, minimum=minimum)

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

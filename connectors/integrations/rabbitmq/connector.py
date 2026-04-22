from __future__ import annotations

import base64
import importlib
import json
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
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


class RabbitMQConnector(BaseConnector):
    connector_id = "rabbitmq"
    auth_type = "credentials"
    category = "integrations"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_AMQP_PORT = 5672
    DEFAULT_AMQPS_PORT = 5671
    DEFAULT_MANAGEMENT_PORT = 15672
    DEFAULT_MANAGEMENT_TLS_PORT = 15671
    DEFAULT_CONNECT_CHECK = "queue"
    VALID_CONNECT_CHECKS = {"none", "queue", "exchange", "management_overview"}
    VALID_READ_MODES = {"get", "queue", "exchange"}
    VALID_PAYLOAD_ENCODINGS = {"auto", "utf8", "base64", "hex", "json"}

    def __init__(self) -> None:
        super().__init__()
        self._sdk: Any = None
        self._channel: Any = None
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
            self.source(
                host=normalized["host"],
                source_type="broker",
                vendor="rabbitmq",
                extra={
                    "port": normalized["port"],
                    "vhost": normalized["vhost"],
                    "queue": normalized.get("queue") or None,
                    "exchange": normalized.get("exchange") or None,
                    "ssl": normalized["ssl_enabled"],
                    "management_enabled": normalized["enable_management_api"],
                    "dry_run": normalized["dry_run"],
                },
            )
            log_event(
                "info",
                "rabbitmq.connect.start",
                connector=self.connector_id,
                source=self._last_source,
                config=self._sanitize_for_log(AuthManager.redact(normalized)),
            )

            if normalized["dry_run"]:
                self.connected = True
                self._last_connect_details = {
                    "mode": "dry_run",
                    "connect_check": normalized["connect_check"],
                    "queue": normalized.get("queue") or None,
                    "exchange": normalized.get("exchange") or None,
                }
                log_event("info", "rabbitmq.connect.ok", connector=self.connector_id, source=self._last_source, details=self._last_connect_details)
                return True

            self._sdk = self._load_sdk()
            connection, channel = self._open_connection(normalized)
            self.client = connection
            self._channel = channel

            check = normalized["connect_check"]
            if check == "queue":
                queue = normalized.get("queue")
                if not queue:
                    raise ConfigError("queue is required when connect_check=queue")
                result, retry_meta = self.with_retry(lambda: channel.queue_declare(queue=queue, passive=True))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "queue",
                    "queue": queue,
                    "message_count": self._safe_attr(result, "method", "message_count"),
                    "consumer_count": self._safe_attr(result, "method", "consumer_count"),
                    "retry": retry_meta,
                }
            elif check == "exchange":
                exchange = normalized.get("exchange")
                if not exchange:
                    raise ConfigError("exchange is required when connect_check=exchange")
                _result, retry_meta = self.with_retry(lambda: channel.exchange_declare(exchange=exchange, exchange_type=normalized["exchange_type"], passive=True))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "exchange",
                    "exchange": exchange,
                    "exchange_type": normalized["exchange_type"],
                    "retry": retry_meta,
                }
            elif check == "management_overview":
                if not normalized["enable_management_api"]:
                    raise ConfigError("enable_management_api must be true when connect_check=management_overview")
                overview, retry_meta = self.with_retry(lambda: self._management_get("/api/overview"))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "management_overview",
                    "cluster_name": overview.get("cluster_name"),
                    "rabbitmq_version": overview.get("rabbitmq_version"),
                    "retry": retry_meta,
                }
            else:
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "none",
                    "host": normalized["host"],
                    "port": normalized["port"],
                }

            self.connected = True
            log_event("info", "rabbitmq.connect.ok", connector=self.connector_id, source=self._last_source, details=self._last_connect_details)
            return True
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "rabbitmq.connect.failed", connector=self.connector_id, source=self._last_source, error={"code": code, "message": message, "details": details})
            self.disconnect()
            self._last_connect_details = {"code": code, "message": message, "details": details}
            return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="broker", vendor="rabbitmq")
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
                        "queue": normalized.get("queue") or None,
                        "exchange": normalized.get("exchange") or None,
                        "max_messages": normalized.get("max_messages"),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            if normalized["mode"] == "queue":
                return self._read_queue_info(normalized, source, start)
            if normalized["mode"] == "exchange":
                return self._read_exchange_info(normalized, source, start)
            return self._read_get(normalized, source, start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "rabbitmq.read.failed", connector=self.connector_id, source=source, query=self._sanitize_for_log(query), error={"code": code, "message": message, "details": details})
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="broker", vendor="rabbitmq")
        try:
            if not self.connected:
                return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")

            records: List[dict] = [{
                "test": "connectivity",
                "mode": self._last_connect_mode,
                "host": self._config.get("host"),
                "port": self._config.get("port"),
                "vhost": self._config.get("vhost"),
                "queue": self._config.get("queue") or None,
                "exchange": self._config.get("exchange") or None,
                "connect_check": self._config.get("connect_check", self.DEFAULT_CONNECT_CHECK),
                "management_enabled": self._config.get("enable_management_api", False),
            }]
            metadata: Dict[str, Any] = {
                "connected": True,
                "mode": self._last_connect_mode,
                "connect_details": self._last_connect_details,
            }

            if self._last_connect_mode == "dry_run":
                return self.ok(source, "raw", records, metadata, time.time() - start)

            if self._config.get("queue"):
                queue_result, queue_retry = self.with_retry(lambda: self._channel.queue_declare(queue=self._config["queue"], passive=True))
                queue_record = {
                    "test": "queue_passive_declare",
                    "queue": self._config["queue"],
                    "message_count": self._safe_attr(queue_result, "method", "message_count"),
                    "consumer_count": self._safe_attr(queue_result, "method", "consumer_count"),
                    "retry": queue_retry,
                }
                records.append(queue_record)
                metadata["queue"] = queue_record

            if self._config.get("exchange"):
                _exchange_result, exchange_retry = self.with_retry(lambda: self._channel.exchange_declare(exchange=self._config["exchange"], exchange_type=self._config["exchange_type"], passive=True))
                exchange_record = {
                    "test": "exchange_passive_declare",
                    "exchange": self._config["exchange"],
                    "exchange_type": self._config["exchange_type"],
                    "retry": exchange_retry,
                }
                records.append(exchange_record)
                metadata["exchange"] = exchange_record

            if self._config.get("enable_management_api"):
                overview, overview_retry = self.with_retry(lambda: self._management_get("/api/overview"))
                overview_record = {
                    "test": "management_overview",
                    "cluster_name": overview.get("cluster_name"),
                    "rabbitmq_version": overview.get("rabbitmq_version"),
                    "queue_totals": overview.get("queue_totals"),
                    "object_totals": overview.get("object_totals"),
                    "retry": overview_retry,
                }
                records.append(overview_record)
                metadata["management"] = overview_record

            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def discover(self) -> list:
        try:
            if not self.connected:
                return [{"hint": "Connect first to enumerate RabbitMQ queues, exchanges and bindings."}]
            if self._config.get("dry_run"):
                queue = self._config.get("queue") or "demo.queue"
                exchange = self._config.get("exchange") or "amq.direct"
                return [
                    {"entity_type": "queue", "name": queue, "vhost": self._config.get("vhost", "/"), "message_count": 3, "consumer_count": 1},
                    {"entity_type": "exchange", "name": exchange, "vhost": self._config.get("vhost", "/"), "exchange_type": self._config.get("exchange_type", "direct")},
                    {"entity_type": "binding", "source": exchange, "destination": queue, "destination_type": "queue", "routing_key": self._config.get("routing_key") or queue},
                ]

            if self._config.get("enable_management_api"):
                return self._discover_via_management()

            out: List[dict] = []
            if self._config.get("queue"):
                result, _meta = self.with_retry(lambda: self._channel.queue_declare(queue=self._config["queue"], passive=True))
                out.append({
                    "entity_type": "queue",
                    "name": self._config["queue"],
                    "vhost": self._config.get("vhost", "/"),
                    "message_count": self._safe_attr(result, "method", "message_count"),
                    "consumer_count": self._safe_attr(result, "method", "consumer_count"),
                    "source": "amqp_passive_declare",
                })
            if self._config.get("exchange"):
                out.append({
                    "entity_type": "exchange",
                    "name": self._config["exchange"],
                    "vhost": self._config.get("vhost", "/"),
                    "exchange_type": self._config.get("exchange_type"),
                    "source": "config",
                })
            if self._config.get("routing_key"):
                out.append({
                    "entity_type": "routing_key_hint",
                    "exchange": self._config.get("exchange") or "",
                    "routing_key": self._config.get("routing_key"),
                })
            if not out:
                out.append({"hint": "Enable the RabbitMQ management API to discover queues, exchanges and bindings beyond configured queue/exchange names."})
            return out
        except Exception as exc:
            log_event("error", "rabbitmq.discover.failed", connector=self.connector_id, error=str(exc), source=self._last_source)
            raise DiscoverError(str(exc), details={"source": self._last_source})

    def disconnect(self) -> None:
        try:
            if self.client is not None:
                try:
                    if hasattr(self.client, "is_open") and self.client.is_open:
                        self.client.close()
                except Exception:
                    pass
        finally:
            self._channel = None
            self._sdk = None
            self._config = {}
            self._last_connect_mode = "live"
            self._last_connect_details = {}
            super().disconnect()

    def _read_get(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        records: List[dict] = []
        empty_polls = 0
        release_actions: List[dict] = []
        for _idx in range(query["max_messages"]):
            result, retry_meta = self.with_retry(lambda: self._channel.basic_get(queue=query["queue"], auto_ack=query["auto_ack"]))
            method, properties, body = result
            if method is None:
                empty_polls += 1
                break
            records.append(self._message_to_record(method, properties, body, query["payload_encoding"], retry_meta))
            release_actions.append(self._release_sampled_message(method, auto_ack=query["auto_ack"], requeue_on_nack=query["requeue_on_nack"]))
        metadata = {
            "operation": "get",
            "queue": query["queue"],
            "requested_max_messages": query["max_messages"],
            "received_messages": len(records),
            "empty_polls": empty_polls,
            "auto_ack": query["auto_ack"],
            "requeue_on_nack": query["requeue_on_nack"],
            "message_release_actions": release_actions,
        }
        if records and len(records) >= query["max_messages"]:
            return self.ok(source, "raw", records, metadata, time.time() - start)
        if records:
            return self.partial(source, "raw", records, metadata, time.time() - start, error={"code": "read_partial", "message": "Queue returned fewer messages than requested", "details": metadata})
        return self.fail(source, "No RabbitMQ messages available in queue", time.time() - start, code="read_empty", details=metadata)

    def _release_sampled_message(self, method: Any, *, auto_ack: bool, requeue_on_nack: bool) -> Dict[str, Any]:
        delivery_tag = getattr(method, "delivery_tag", None)
        if auto_ack or delivery_tag is None:
            return {"delivery_tag": delivery_tag, "action": "auto_ack" if auto_ack else "none"}
        if hasattr(self._channel, "basic_nack"):
            self._channel.basic_nack(delivery_tag=delivery_tag, multiple=False, requeue=requeue_on_nack)
            return {"delivery_tag": delivery_tag, "action": "nack", "requeue": requeue_on_nack}
        if hasattr(self._channel, "basic_reject"):
            self._channel.basic_reject(delivery_tag=delivery_tag, requeue=requeue_on_nack)
            return {"delivery_tag": delivery_tag, "action": "reject", "requeue": requeue_on_nack}
        raise ReadError(
            "RabbitMQ channel does not support releasing sampled messages when auto_ack=false",
            details={"delivery_tag": delivery_tag, "requeue_on_nack": requeue_on_nack},
        )

    def _read_queue_info(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        result, retry_meta = self.with_retry(lambda: self._channel.queue_declare(queue=query["queue"], passive=True))
        record = {
            "entity_type": "queue",
            "name": query["queue"],
            "vhost": self._config.get("vhost", "/"),
            "message_count": self._safe_attr(result, "method", "message_count"),
            "consumer_count": self._safe_attr(result, "method", "consumer_count"),
        }
        return self.ok(source, "raw", [record], {"operation": "queue", "retry": retry_meta}, time.time() - start)

    def _read_exchange_info(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        _result, retry_meta = self.with_retry(lambda: self._channel.exchange_declare(exchange=query["exchange"], exchange_type=query["exchange_type"], passive=True))
        record = {
            "entity_type": "exchange",
            "name": query["exchange"],
            "vhost": self._config.get("vhost", "/"),
            "exchange_type": query["exchange_type"],
        }
        return self.ok(source, "raw", [record], {"operation": "exchange", "retry": retry_meta}, time.time() - start)

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None or self._channel is None:
            raise PermanentConnectionError("Not connected", details={"connected": self.connected})

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        normalized = dict(AuthManager.resolve_config(config or {}))
        normalized["host"] = self._normalize_string(normalized.get("host"), field="host")
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_AMQPS_PORT if self._coerce_bool(normalized.get("ssl", False), field="ssl") else self.DEFAULT_AMQP_PORT), field="port", minimum=1, maximum=65535)
        normalized["username"] = self._normalize_string(normalized.get("username") or normalized.get("user") or "guest", field="username")
        normalized["password"] = normalized.get("password")
        normalized["vhost"] = self._normalize_vhost(normalized.get("vhost", "/"))
        normalized["queue"] = self._normalize_string(normalized.get("queue"), field="queue", allow_empty=True)
        normalized["exchange"] = self._normalize_string(normalized.get("exchange"), field="exchange", allow_empty=True)
        normalized["routing_key"] = self._normalize_string(normalized.get("routing_key"), field="routing_key", allow_empty=True)
        normalized["exchange_type"] = self._normalize_string(normalized.get("exchange_type") or "direct", field="exchange_type")
        normalized["ssl"] = self._coerce_bool(normalized.get("ssl", False), field="ssl")
        normalized["ssl_enabled"] = normalized["ssl"] or int(normalized["port"]) == self.DEFAULT_AMQPS_PORT
        normalized["verify_ssl"] = self._coerce_bool(normalized.get("verify_ssl", True), field="verify_ssl")
        normalized["ssl_ca_file"] = self._normalize_string(normalized.get("ssl_ca_file") or normalized.get("ca_file"), field="ssl_ca_file", allow_empty=True)
        normalized["ssl_cert_file"] = self._normalize_string(normalized.get("ssl_cert_file") or normalized.get("cert_file"), field="ssl_cert_file", allow_empty=True)
        normalized["ssl_key_file"] = self._normalize_string(normalized.get("ssl_key_file") or normalized.get("key_file"), field="ssl_key_file", allow_empty=True)
        normalized["ssl_server_hostname"] = self._normalize_string(normalized.get("ssl_server_hostname") or normalized["host"], field="ssl_server_hostname")
        normalized["heartbeat_seconds"] = self._coerce_int(normalized.get("heartbeat_seconds", 30), field="heartbeat_seconds", minimum=0)
        normalized["blocked_connection_timeout_seconds"] = self._coerce_float(normalized.get("blocked_connection_timeout_seconds", 10.0), field="blocked_connection_timeout_seconds", minimum=0.1)
        normalized["socket_timeout_seconds"] = self._coerce_float(normalized.get("socket_timeout_seconds", 10.0), field="socket_timeout_seconds", minimum=0.1)
        normalized["stack_timeout_seconds"] = self._coerce_float(normalized.get("stack_timeout_seconds", 15.0), field="stack_timeout_seconds", minimum=0.1)
        normalized["connection_attempts"] = self._coerce_int(normalized.get("connection_attempts", 1), field="connection_attempts", minimum=1)
        normalized["retry_delay_seconds"] = self._coerce_float(normalized.get("retry_delay_seconds", 0.5), field="retry_delay_seconds", minimum=0.0)
        normalized["connect_check"] = str(normalized.get("connect_check") or self.DEFAULT_CONNECT_CHECK).strip().lower()
        normalized["enable_management_api"] = self._coerce_bool(normalized.get("enable_management_api", False), field="enable_management_api")
        normalized["management_scheme"] = str(normalized.get("management_scheme") or ("https" if normalized["ssl_enabled"] else "http")).strip().lower()
        normalized["management_host"] = self._normalize_string(normalized.get("management_host") or normalized["host"], field="management_host")
        normalized["management_port"] = self._coerce_int(normalized.get("management_port", self.DEFAULT_MANAGEMENT_TLS_PORT if normalized["management_scheme"] == "https" else self.DEFAULT_MANAGEMENT_PORT), field="management_port", minimum=1, maximum=65535)
        normalized["management_timeout_seconds"] = self._coerce_float(normalized.get("management_timeout_seconds", normalized.get("socket_timeout_seconds", 10.0)), field="management_timeout_seconds", minimum=0.1)
        normalized["management_username"] = self._normalize_string(normalized.get("management_username") or normalized["username"], field="management_username")
        normalized["management_password"] = normalized.get("management_password") if normalized.get("management_password") not in (None, "") else normalized.get("password")
        normalized["management_verify_ssl"] = self._coerce_bool(normalized.get("management_verify_ssl", normalized["verify_ssl"]), field="management_verify_ssl")
        normalized["management_ca_file"] = self._normalize_string(normalized.get("management_ca_file") or normalized["ssl_ca_file"], field="management_ca_file", allow_empty=True)
        normalized["management_page_size"] = self._coerce_int(normalized.get("management_page_size", 100), field="management_page_size", minimum=1, maximum=1000)
        normalized["discover_max_items"] = self._coerce_int(normalized.get("discover_max_items", 200), field="discover_max_items", minimum=1, maximum=5000)
        normalized["discover_include_bindings"] = self._coerce_bool(normalized.get("discover_include_bindings", True), field="discover_include_bindings")
        normalized["include_default_exchanges"] = self._coerce_bool(normalized.get("include_default_exchanges", False), field="include_default_exchanges")
        normalized["payload_encoding"] = str(normalized.get("payload_encoding") or "auto").strip().lower()
        normalized["read_max_messages"] = self._coerce_int(normalized.get("read_max_messages", 10), field="read_max_messages", minimum=1, maximum=1000)
        normalized["auto_ack"] = self._coerce_bool(normalized.get("auto_ack", True), field="auto_ack")
        normalized["requeue_on_nack"] = self._coerce_bool(normalized.get("requeue_on_nack", True), field="requeue_on_nack")
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", 0.5), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", 2.0), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", 4.0), field="retry_max_delay_seconds", minimum=0.0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(normalized["timeout_seconds"], normalized["management_timeout_seconds"])), field="retry_total_time_budget_seconds", minimum=0.1)

        if normalized.get("password") in (None, ""):
            raise AuthError("password is required")
        if normalized["connect_check"] not in self.VALID_CONNECT_CHECKS:
            raise ConfigError(f"connect_check must be one of {', '.join(sorted(self.VALID_CONNECT_CHECKS))}")
        if normalized["payload_encoding"] not in self.VALID_PAYLOAD_ENCODINGS:
            raise ConfigError(f"payload_encoding must be one of {', '.join(sorted(self.VALID_PAYLOAD_ENCODINGS))}")
        if normalized["exchange_type"] not in {"direct", "fanout", "topic", "headers", "x-delayed-message"}:
            raise ConfigError("exchange_type must be one of direct, fanout, topic, headers, x-delayed-message")
        if normalized["ssl_cert_file"] and not normalized["ssl_key_file"]:
            raise ConfigError("ssl_key_file is required when ssl_cert_file is provided")
        if normalized["ssl_key_file"] and not normalized["ssl_cert_file"]:
            raise ConfigError("ssl_cert_file is required when ssl_key_file is provided")
        if normalized["connect_check"] == "queue" and not normalized["dry_run"] and not normalized["queue"]:
            raise ConfigError("queue is required when connect_check=queue")
        if normalized["connect_check"] == "exchange" and not normalized["dry_run"] and not normalized["exchange"]:
            raise ConfigError("exchange is required when connect_check=exchange")
        if normalized["connect_check"] == "management_overview":
            if not normalized["enable_management_api"]:
                raise ConfigError("enable_management_api must be true when connect_check=management_overview")
            if normalized.get("management_password") in (None, ""):
                raise AuthError("management_password or password is required when management API is enabled")
        return normalized

    def _normalize_read_query(self, query: dict) -> Dict[str, Any]:
        normalized = dict(query or {})
        normalized["mode"] = str(normalized.get("mode") or ("get" if self._config.get("queue") else "queue" if self._config.get("queue") else "exchange")).strip().lower()
        normalized["queue"] = self._normalize_string(normalized.get("queue") or self._config.get("queue"), field="queue", allow_empty=True)
        normalized["exchange"] = self._normalize_string(normalized.get("exchange") or self._config.get("exchange"), field="exchange", allow_empty=True)
        normalized["exchange_type"] = self._normalize_string(normalized.get("exchange_type") or self._config.get("exchange_type") or "direct", field="exchange_type")
        normalized["max_messages"] = self._coerce_int(normalized.get("max_messages", self._config.get("read_max_messages", 10)), field="max_messages", minimum=1, maximum=1000)
        normalized["auto_ack"] = self._coerce_bool(normalized.get("auto_ack", self._config.get("auto_ack", True)), field="auto_ack")
        normalized["requeue_on_nack"] = self._coerce_bool(normalized.get("requeue_on_nack", self._config.get("requeue_on_nack", True)), field="requeue_on_nack")
        normalized["payload_encoding"] = str(normalized.get("payload_encoding") or self._config.get("payload_encoding") or "auto").strip().lower()
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        if normalized["mode"] not in self.VALID_READ_MODES:
            raise ConfigError(f"mode must be one of {', '.join(sorted(self.VALID_READ_MODES))}")
        if normalized["payload_encoding"] not in self.VALID_PAYLOAD_ENCODINGS:
            raise ConfigError(f"payload_encoding must be one of {', '.join(sorted(self.VALID_PAYLOAD_ENCODINGS))}")
        if normalized["mode"] in {"get", "queue"} and not normalized["queue"]:
            raise ConfigError("queue is required for the selected read mode")
        if normalized["mode"] == "exchange" and not normalized["exchange"]:
            raise ConfigError("exchange is required for the selected read mode")
        if normalized["mode"] != "get" and not normalized["auto_ack"]:
            raise ConfigError("auto_ack=false is only supported for mode=get")
        return normalized

    def _load_sdk(self) -> Any:
        try:
            return importlib.import_module("pika")
        except Exception as exc:  # pragma: no cover
            raise PermanentConnectionError(
                "pika is not installed; install requirements/integrations.txt to enable rabbitmq",
                details={"error": str(exc), "preferred_driver": "pika"},
            ) from exc

    def _open_connection(self, config: Dict[str, Any]):
        pika = self._sdk or self._load_sdk()
        credentials = pika.PlainCredentials(config["username"], config["password"])
        ssl_options = self._build_ssl_options(config)
        params = pika.ConnectionParameters(
            host=config["host"],
            port=config["port"],
            virtual_host=config["vhost"],
            credentials=credentials,
            heartbeat=config["heartbeat_seconds"],
            blocked_connection_timeout=config["blocked_connection_timeout_seconds"],
            socket_timeout=config["socket_timeout_seconds"],
            stack_timeout=config["stack_timeout_seconds"],
            connection_attempts=config["connection_attempts"],
            retry_delay=config["retry_delay_seconds"],
            ssl_options=ssl_options,
        )
        connection, retry_meta = self.with_retry(lambda: self._connect_blocking(pika, params, config))
        channel = connection.channel()
        return connection, channel

    def _connect_blocking(self, pika: Any, params: Any, config: Dict[str, Any]):
        if not config["ssl_enabled"]:
            self._tcp_preflight(config["host"], config["port"], config["socket_timeout_seconds"])
        return pika.BlockingConnection(params)

    def _build_ssl_options(self, config: Dict[str, Any]):
        if not config["ssl_enabled"]:
            return None
        pika = self._sdk or self._load_sdk()
        context = ssl.create_default_context(cafile=config["ssl_ca_file"] or None)
        if not config["verify_ssl"]:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        if config["ssl_cert_file"] and config["ssl_key_file"]:
            context.load_cert_chain(config["ssl_cert_file"], config["ssl_key_file"])
        return pika.SSLOptions(context, config["ssl_server_hostname"])

    def _tcp_preflight(self, host: str, port: int, timeout_seconds: float) -> None:
        with socket.create_connection((host, port), timeout=timeout_seconds):
            return

    def _management_get(self, path: str) -> dict:
        if not self._config.get("enable_management_api"):
            raise PermanentConnectionError("Management API is disabled", details={"enable_management_api": False})
        scheme = self._config["management_scheme"]
        host = self._config["management_host"]
        port = self._config["management_port"]
        url = f"{scheme}://{host}:{port}{path}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        userpass = f"{self._config['management_username']}:{self._config['management_password']}".encode("utf-8")
        req.add_header("Authorization", "Basic " + base64.b64encode(userpass).decode("ascii"))
        context = None
        if scheme == "https":
            context = ssl.create_default_context(cafile=self._config.get("management_ca_file") or None)
            if not self._config.get("management_verify_ssl", True):
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(req, timeout=self._config["management_timeout_seconds"], context=context) as response:
                payload = response.read().decode("utf-8")
                return json.loads(payload) if payload else {}
        except urllib.error.HTTPError as exc:
            payload = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
            if exc.code in {401, 403}:
                raise AuthError(f"Management API authentication failed: HTTP {exc.code}", details={"status": exc.code, "body": payload[:500]}) from exc
            if exc.code == 404:
                raise ReadError(f"Management API resource not found: {path}", details={"status": exc.code, "path": path}) from exc
            raise TransientConnectionError(f"Management API request failed: HTTP {exc.code}", details={"status": exc.code, "path": path, "body": payload[:500]}) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            message = str(reason)
            if any(marker in message.lower() for marker in ["certificate", "ssl", "tls"]):
                raise AuthError("Management API TLS validation failed", details={"error": message, "path": path}) from exc
            raise TransientConnectionError("Management API request failed", details={"error": message, "path": path}) from exc

    def _discover_via_management(self) -> List[dict]:
        vhost = self._config.get("vhost", "/")
        encoded_vhost = urllib.parse.quote(vhost, safe="")
        max_items = self._config.get("discover_max_items", 200)
        page_size = min(self._config.get("management_page_size", 100), max_items)
        out: List[dict] = []

        queues, _queues_retry = self.with_retry(lambda: self._management_get(f"/api/queues/{encoded_vhost}?page=1&page_size={page_size}&disable_stats=true"))
        for item in list(queues or [])[:max_items]:
            out.append({
                "entity_type": "queue",
                "name": item.get("name"),
                "vhost": item.get("vhost"),
                "durable": item.get("durable"),
                "auto_delete": item.get("auto_delete"),
                "exclusive": item.get("exclusive"),
                "arguments": item.get("arguments") or {},
                "source": "management_api",
            })

        exchanges, _exchanges_retry = self.with_retry(lambda: self._management_get(f"/api/exchanges/{encoded_vhost}?page=1&page_size={page_size}&disable_stats=true"))
        for item in list(exchanges or [])[:max_items]:
            if not self._config.get("include_default_exchanges", False) and item.get("name", "").startswith("amq."):
                continue
            out.append({
                "entity_type": "exchange",
                "name": item.get("name"),
                "vhost": item.get("vhost"),
                "exchange_type": item.get("type"),
                "durable": item.get("durable"),
                "auto_delete": item.get("auto_delete"),
                "internal": item.get("internal"),
                "arguments": item.get("arguments") or {},
                "source": "management_api",
            })

        if self._config.get("discover_include_bindings", True):
            bindings, _bindings_retry = self.with_retry(lambda: self._management_get(f"/api/bindings/{encoded_vhost}?page=1&page_size={page_size}"))
            for item in list(bindings or [])[:max_items]:
                out.append({
                    "entity_type": "binding",
                    "source": item.get("source"),
                    "vhost": item.get("vhost"),
                    "destination": item.get("destination"),
                    "destination_type": item.get("destination_type"),
                    "routing_key": item.get("routing_key"),
                    "arguments": item.get("arguments") or {},
                    "source_api": "management_api",
                })
        return out

    def _message_to_record(self, method: Any, properties: Any, body: Any, payload_encoding: str, retry_meta: dict) -> Dict[str, Any]:
        raw = bytes(body or b"")
        headers = {}
        if properties is not None:
            headers = dict(getattr(properties, "headers", {}) or {})
        return {
            "queue": getattr(method, "routing_key", None),
            "delivery_tag": getattr(method, "delivery_tag", None),
            "exchange": getattr(method, "exchange", None),
            "routing_key": getattr(method, "routing_key", None),
            "redelivered": getattr(method, "redelivered", None),
            "message_count_hint": getattr(method, "message_count", None),
            "content_type": getattr(properties, "content_type", None) if properties is not None else None,
            "content_encoding": getattr(properties, "content_encoding", None) if properties is not None else None,
            "correlation_id": getattr(properties, "correlation_id", None) if properties is not None else None,
            "reply_to": getattr(properties, "reply_to", None) if properties is not None else None,
            "message_id": getattr(properties, "message_id", None) if properties is not None else None,
            "timestamp": self._property_timestamp_to_iso(getattr(properties, "timestamp", None) if properties is not None else None),
            "headers": headers,
            "body": self._decode_payload(raw, payload_encoding),
            "body_encoding": self._effective_encoding(raw, payload_encoding),
            "size_bytes": len(raw),
            "retry": retry_meta,
        }

    def _dry_run_records(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        if query["mode"] == "queue":
            return [{"entity_type": "queue", "name": query["queue"], "vhost": self._config.get("vhost", "/"), "message_count": 7, "consumer_count": 2}]
        if query["mode"] == "exchange":
            return [{"entity_type": "exchange", "name": query["exchange"], "vhost": self._config.get("vhost", "/"), "exchange_type": query["exchange_type"]}]
        return [{
            "queue": query["queue"],
            "delivery_tag": 1,
            "exchange": self._config.get("exchange") or "amq.direct",
            "routing_key": query["queue"],
            "redelivered": False,
            "message_count_hint": 0,
            "content_type": "application/json",
            "content_encoding": None,
            "correlation_id": "dry-run-correlation",
            "reply_to": None,
            "message_id": "dry-run-message-id",
            "timestamp": "2026-04-20T00:00:00Z",
            "headers": {"source": "dry-run"},
            "body": {"message": "hello from rabbitmq dry-run"},
            "body_encoding": "json",
            "size_bytes": 37,
            "retry": {"attempts": 1, "retried": False, "elapsed_seconds": 0.0},
        }]

    def _decode_payload(self, payload: bytes, mode: str) -> Any:
        encoding = self._effective_encoding(payload, mode)
        if encoding == "json":
            return json.loads(payload.decode("utf-8"))
        if encoding == "utf8":
            return payload.decode("utf-8")
        if encoding == "hex":
            return payload.hex()
        return base64.b64encode(payload).decode("ascii")

    def _effective_encoding(self, payload: bytes, mode: str) -> str:
        if mode == "utf8":
            return "utf8"
        if mode == "base64":
            return "base64"
        if mode == "hex":
            return "hex"
        if mode == "json":
            return "json"
        try:
            text = payload.decode("utf-8")
            json.loads(text)
            return "json"
        except Exception:
            try:
                payload.decode("utf-8")
                return "utf8"
            except Exception:
                return "base64"

    def _property_timestamp_to_iso(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        try:
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(value)))
        except Exception:
            return str(value)

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            return {k: self._sanitize_for_log(v, key_name=k) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(v, key_name=key_name) for v in value]
        if any(marker in lowered for marker in ("password", "secret", "token", "key_password")):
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
        if any(marker in lowered_message for marker in ["auth", "access refused", "login", "credential", "permission", "403", "401", "ssl"]):
            return "auth_error", message, details
        if any(marker in lowered_message for marker in ["timed out", "timeout", "temporarily unavailable", "connection reset", "connection refused", "socket", "unreachable", "eof"]):
            return "transient_connection_error", message, details
        if any(marker in lowered_message for marker in ["not found", "404", "no such queue", "not_found", "channel closed"]):
            return "read_error", message, details
        if any(marker in lowered_name for marker in ["probableauthenticationerror", "accessrefused"]):
            return "auth_error", message, details
        if any(marker in lowered_name for marker in ["amqpconnectionerror", "streamlosterror", "connectionerror", "timeouterror"]):
            return "transient_connection_error", message, details
        return getattr(exc, "code", "exception"), message, details

    def _safe_attr(self, value: Any, *path: str) -> Any:
        current = value
        for key in path:
            current = getattr(current, key, None)
            if current is None:
                return None
        return current

    def _normalize_vhost(self, value: Any) -> str:
        if value in (None, ""):
            return "/"
        if not isinstance(value, str):
            raise ConfigError("vhost must be a string")
        text = value.strip()
        if any(ch in text for ch in ["\n", "\r", "\x00"]):
            raise ConfigError("vhost contains forbidden characters")
        return text or "/"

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

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

from __future__ import annotations

import base64
import json
import queue
import re
import socket
import time
from typing import Any, Dict, List, Optional, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import RetryPolicy


class MQTTConnector(BaseConnector):
    connector_id = "mqtt"
    auth_type = "credentials"
    category = "ot"

    SUPPORTED_PROTOCOLS = {
        "3.1": "MQTTv31",
        "3.1.1": "MQTTv311",
        "311": "MQTTv311",
        "5": "MQTTv5",
        "5.0": "MQTTv5",
    }
    VALID_TRANSPORTS = {"tcp", "websockets"}
    VALID_PAYLOAD_MODES = {"auto", "json", "text", "hex", "base64"}
    DEFAULT_KEEPALIVE_SECONDS = 60
    MAX_KEEPALIVE_SECONDS = 3600
    MAX_READ_MESSAGES = 1000
    MAX_PAYLOAD_PREVIEW_BYTES = 64 * 1024

    def __init__(self) -> None:
        super().__init__()
        self._message_queue: queue.Queue = queue.Queue()
        self._connect_event = None
        self._disconnect_event = None
        self._subscribe_event = None
        self._last_connect_error: Optional[dict] = None
        self._last_subscribe_error: Optional[dict] = None
        self._last_disconnect_reason: Optional[dict] = None
        self._active_subscription: List[tuple[str, int]] = []
        self._loop_started = False
        self._mqtt_module = None
        self._read_timeout_seconds = float(self.timeout_seconds)
        self._connect_timeout_seconds = float(self.timeout_seconds)
        self._last_connect_mode = "live"
        self._runtime_config: Dict[str, Any] = {}

    def _reset_runtime_state(self) -> None:
        import threading

        self._connect_event = threading.Event()
        self._disconnect_event = threading.Event()
        self._subscribe_event = threading.Event()
        self._last_connect_error = None
        self._last_subscribe_error = None
        self._last_disconnect_reason = None
        self._active_subscription = []
        self._drain_messages()

    def _drain_messages(self) -> None:
        while True:
            try:
                self._message_queue.get_nowait()
            except queue.Empty:
                return

    def _reason_code_to_payload(self, reason_code: Any) -> dict:
        value = getattr(reason_code, "value", reason_code)
        value = getattr(value, "value", value)
        text = getattr(reason_code, "getName", lambda: str(reason_code))()
        is_failure = getattr(reason_code, "is_failure", None)
        return {
            "value": value,
            "text": text,
            "is_failure": bool(is_failure) if is_failure is not None else None,
        }

    def _is_connect_success(self, payload: dict) -> bool:
        return payload.get("value") == 0 and payload.get("is_failure") not in (True,)

    def _is_subscribe_failure(self, payload: dict) -> bool:
        if payload.get("is_failure") is True:
            return True
        value = payload.get("value")
        return isinstance(value, int) and value >= 128

    def _resolve_protocol(self, mqtt: Any, value: Any):
        key = str(value or "3.1.1").lower()
        attr = self.SUPPORTED_PROTOCOLS.get(key)
        if attr is None:
            raise ConfigError("protocol must be one of 3.1, 3.1.1, 5")
        return getattr(mqtt, attr, getattr(mqtt, "MQTTv311", 4))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = self.resolve_config(config)
        self.require(resolved, ["host"])

        normalized = dict(resolved)
        normalized["host"] = str(normalized["host"]).strip()
        normalized["port"] = int(normalized.get("port", 1883))
        normalized["vendor"] = str(normalized.get("vendor", "generic"))
        normalized["transport"] = str(normalized.get("transport", "tcp")).lower()
        normalized["protocol"] = str(normalized.get("protocol", "3.1.1"))
        normalized["client_id"] = str(normalized.get("client_id", ""))
        normalized["clean_session"] = bool(normalized.get("clean_session", True))
        normalized["timeout_seconds"] = int(normalized.get("timeout_seconds", self.timeout_seconds))
        normalized["read_timeout_seconds"] = float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]))
        normalized["connect_timeout_seconds"] = float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]))
        normalized["keepalive_seconds"] = int(normalized.get("keepalive_seconds", self.DEFAULT_KEEPALIVE_SECONDS))
        normalized["max_retries"] = int(normalized.get("max_retries", self.max_retries))
        normalized["reconnect_min_delay_seconds"] = int(normalized.get("reconnect_min_delay_seconds", 1))
        normalized["reconnect_max_delay_seconds"] = int(normalized.get("reconnect_max_delay_seconds", 30))
        normalized["max_inflight_messages"] = int(normalized.get("max_inflight_messages", 20))
        normalized["max_queued_messages"] = int(normalized.get("max_queued_messages", 0))

        if not normalized["host"]:
            raise ConfigError("host must not be empty")
        if normalized["port"] <= 0 or normalized["port"] > 65535:
            raise ConfigError("port must be between 1 and 65535")
        if normalized["transport"] not in self.VALID_TRANSPORTS:
            raise ConfigError("transport must be tcp or websockets")
        if str(normalized["protocol"]).lower() not in self.SUPPORTED_PROTOCOLS:
            raise ConfigError("protocol must be one of 3.1, 3.1.1, 5")
        if normalized["timeout_seconds"] <= 0:
            raise ConfigError("timeout_seconds must be > 0")
        if normalized["read_timeout_seconds"] <= 0:
            raise ConfigError("read_timeout_seconds must be > 0")
        if normalized["connect_timeout_seconds"] <= 0:
            raise ConfigError("connect_timeout_seconds must be > 0")
        if normalized["keepalive_seconds"] <= 0 or normalized["keepalive_seconds"] > self.MAX_KEEPALIVE_SECONDS:
            raise ConfigError(f"keepalive_seconds must be between 1 and {self.MAX_KEEPALIVE_SECONDS}")
        if normalized["max_retries"] < 0:
            raise ConfigError("max_retries must be >= 0")
        if normalized["reconnect_min_delay_seconds"] < 0 or normalized["reconnect_max_delay_seconds"] < 0:
            raise ConfigError("reconnect delay values must be >= 0")
        if normalized["reconnect_max_delay_seconds"] < normalized["reconnect_min_delay_seconds"]:
            raise ConfigError("reconnect_max_delay_seconds must be >= reconnect_min_delay_seconds")
        if normalized["max_inflight_messages"] <= 0:
            raise ConfigError("max_inflight_messages must be >= 1")
        if normalized["max_queued_messages"] < 0:
            raise ConfigError("max_queued_messages must be >= 0")
        if normalized.get("username") and normalized.get("password") in (None, ""):
            raise ConfigError("password is required when username is provided")
        if normalized.get("tls_insecure") and not (normalized.get("tls") or normalized["port"] == 8883 or normalized.get("ca_certs")):
            raise ConfigError("tls_insecure requires TLS to be enabled")

        return normalized

    def _build_client(self, config: dict):
        import paho.mqtt.client as mqtt

        self._mqtt_module = mqtt
        protocol = self._resolve_protocol(mqtt, config.get("protocol", "3.1.1"))
        protocol_key = str(config.get("protocol", "3.1.1")).lower()
        client_id = config.get("client_id", "")
        transport = config.get("transport", "tcp")
        clean_session = bool(config.get("clean_session", True))

        callback_api = getattr(getattr(mqtt, "CallbackAPIVersion", None), "VERSION2", None)
        kwargs = {
            "client_id": client_id,
            "protocol": protocol,
            "transport": transport,
        }
        if callback_api is not None:
            kwargs = {"callback_api_version": callback_api, **kwargs}
        if protocol_key != "5" and protocol_key != "5.0":
            kwargs["clean_session"] = clean_session

        try:
            client = mqtt.Client(**kwargs)
        except TypeError:
            fallback_kwargs = {
                "client_id": client_id,
                "protocol": protocol,
                "transport": transport,
            }
            if protocol_key != "5" and protocol_key != "5.0":
                fallback_kwargs["clean_session"] = clean_session
            client = mqtt.Client(**fallback_kwargs)

        if hasattr(client, "enable_logger"):
            client.enable_logger()
        if hasattr(client, "reconnect_delay_set"):
            client.reconnect_delay_set(
                min_delay=int(config.get("reconnect_min_delay_seconds", 1)),
                max_delay=int(config.get("reconnect_max_delay_seconds", 30)),
            )
        if hasattr(client, "max_inflight_messages_set"):
            client.max_inflight_messages_set(int(config.get("max_inflight_messages", 20)))
        if hasattr(client, "max_queued_messages_set"):
            client.max_queued_messages_set(int(config.get("max_queued_messages", 0)))
        if hasattr(client, "ws_set_options") and transport == "websockets" and config.get("websocket_path"):
            client.ws_set_options(path=str(config["websocket_path"]))
        if config.get("username"):
            client.username_pw_set(config["username"], config.get("password", ""))
        self._configure_tls(client, config)
        self._attach_callbacks(client)
        return client

    def _configure_tls(self, client: Any, config: dict) -> None:
        tls_enabled = bool(config.get("tls")) or int(config.get("port", 1883)) == 8883 or bool(config.get("ca_certs"))
        if not tls_enabled:
            return
        cert_reqs = str(config.get("cert_reqs", "required")).lower()
        ssl_module = __import__("ssl")
        cert_map = {
            "none": ssl_module.CERT_NONE,
            "optional": ssl_module.CERT_OPTIONAL,
            "required": ssl_module.CERT_REQUIRED,
        }
        if cert_reqs not in cert_map:
            raise ConfigError("cert_reqs must be one of none, optional, required")
        client.tls_set(
            ca_certs=config.get("ca_certs"),
            certfile=config.get("certfile"),
            keyfile=config.get("keyfile"),
            cert_reqs=cert_map[cert_reqs],
            tls_version=getattr(ssl_module, str(config.get("tls_version")), None) if config.get("tls_version") else None,
        )
        if config.get("tls_insecure") is not None:
            client.tls_insecure_set(bool(config.get("tls_insecure")))

    def _attach_callbacks(self, client: Any) -> None:
        def on_connect(_client, _userdata, _flags, reason_code, _properties=None):
            payload = self._reason_code_to_payload(reason_code)
            if self._is_connect_success(payload):
                self.connected = True
                self._last_connect_error = None
                log_event("info", "mqtt_connected", connector=self.connector_id, source=self._last_source)
                if self._active_subscription:
                    _client.subscribe(self._active_subscription)
            else:
                self.connected = False
                self._last_connect_error = payload
                log_event("error", "mqtt_connect_rejected", connector=self.connector_id, source=self._last_source, reason=payload)
            if self._connect_event is not None:
                self._connect_event.set()

        def on_disconnect(_client, _userdata, reason_code, _properties=None):
            payload = self._reason_code_to_payload(reason_code)
            self.connected = False
            self._last_disconnect_reason = payload
            if self._disconnect_event is not None:
                self._disconnect_event.set()
            level = "info" if payload.get("value") in (0, None) else "warning"
            log_event(level, "mqtt_disconnected", connector=self.connector_id, source=self._last_source, reason=payload)

        def on_subscribe(_client, _userdata, _mid, reason_code_list, _properties=None):
            reasons = [self._reason_code_to_payload(item) for item in (reason_code_list or [])]
            rejected = [item for item in reasons if self._is_subscribe_failure(item)]
            if rejected:
                self._last_subscribe_error = {
                    "code": "subscribe_rejected",
                    "message": "Broker rejected MQTT subscription",
                    "details": {"reasons": rejected},
                }
                log_event("error", "mqtt_subscribe_rejected", connector=self.connector_id, source=self._last_source, reasons=rejected)
            else:
                self._last_subscribe_error = None
            if self._subscribe_event is not None:
                self._subscribe_event.set()

        def on_message(_client, _userdata, message):
            self._message_queue.put(message)

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_subscribe = on_subscribe
        client.on_message = on_message

    def _tcp_preflight(self, host: str, port: int) -> None:
        with socket.create_connection((host, port), timeout=self._connect_timeout_seconds):
            return

    def _connection_summary(self) -> Dict[str, Any]:
        source = self._last_source or self.source()
        transport = source.get("transport", self._runtime_config.get("transport", "tcp"))
        protocol = source.get("protocol", self._runtime_config.get("protocol", "3.1.1"))
        tls_enabled = bool(source.get("tls", self._runtime_config.get("tls") or source.get("port") == 8883 or self._runtime_config.get("ca_certs")))
        return {
            "mode": self._last_connect_mode,
            "connected": bool(self.connected),
            "transport": transport,
            "protocol": protocol,
            "tls": tls_enabled,
            "host": source.get("host", "unknown"),
            "port": source.get("port", self._runtime_config.get("port", 1883)),
            "client_id": source.get("client_id", self._runtime_config.get("client_id") or None),
            "username_supplied": bool(self._runtime_config.get("username")),
            "websocket_path": self._runtime_config.get("websocket_path") if transport == "websockets" else None,
            "keepalive_seconds": int(self._runtime_config.get("keepalive_seconds", self.DEFAULT_KEEPALIVE_SECONDS)),
            "connect_timeout_seconds": float(self._connect_timeout_seconds),
            "read_timeout_seconds": float(self._read_timeout_seconds),
            "max_retries": int(self._runtime_config.get("max_retries", self.max_retries)),
        }

    def _supported_read_query_fields(self) -> List[str]:
        return [
            "topic",
            "topics",
            "qos",
            "max_messages",
            "read_timeout_seconds",
            "include_retained",
            "topic_regex",
            "topic_exclude_regex",
            "payload_contains",
            "json_required_keys",
            "json_field_equals",
            "payload_mode",
            "parse_json",
            "payload_preview_bytes",
            "dry_run",
        ]

    def connect(self, config: dict) -> bool:
        client = None
        try:
            config = self._normalize_config(config)
            host = str(config["host"])
            port = int(config.get("port", 1883))
            vendor = config.get("vendor", "generic")
            transport = str(config.get("transport", "tcp"))
            self.timeout_seconds = int(config.get("timeout_seconds", self.timeout_seconds))
            self._read_timeout_seconds = float(config.get("read_timeout_seconds", self.timeout_seconds))
            self._connect_timeout_seconds = float(config.get("connect_timeout_seconds", self.timeout_seconds))
            self._runtime_config = dict(config)
            self.retry_policy = RetryPolicy(
                max_retries=int(config.get("max_retries", self.max_retries)),
                total_time_budget_seconds=max(self._connect_timeout_seconds, 1.0),
            )
            self.source(
                host=host,
                source_type="broker",
                vendor=vendor,
                extra={
                    "port": port,
                    "transport": transport,
                    "protocol": str(config.get("protocol", "3.1.1")),
                    "tls": bool(config.get("tls") or port == 8883 or config.get("ca_certs")),
                    "client_id": config.get("client_id") or None,
                },
            )
            self.disconnect()
            self._reset_runtime_state()
            self._last_connect_mode = "dry_run" if config.get("dry_run", False) else "live"
            log_event(
                "info",
                "mqtt_connect_start",
                connector=self.connector_id,
                source=self._last_source,
                config=AuthManager.redact(config),
            )
            if config.get("dry_run", False):
                self.connected = True
                return True
            if transport in {"tcp", "websockets"}:
                self.with_retry(lambda: self._tcp_preflight(host, port))
            client = self._build_client(config)
            self.with_retry(lambda: client.connect(host, port, keepalive=int(config.get("keepalive_seconds", self.DEFAULT_KEEPALIVE_SECONDS))))
            client.loop_start()
            self._loop_started = True
            if not self._connect_event.wait(timeout=self._connect_timeout_seconds):
                raise TransientConnectionError("Timed out waiting for MQTT CONNACK", details={"timeout_seconds": self._connect_timeout_seconds})
            if self._last_connect_error:
                raise PermanentConnectionError("MQTT broker rejected connection", details=self._last_connect_error)
            self.client = client
            self.connected = True
            return True
        except Exception as exc:
            log_event(
                "error",
                "mqtt_connect_failed",
                connector=self.connector_id,
                source=self._last_source,
                error={
                    "type": exc.__class__.__name__,
                    "message": str(exc),
                    "details": getattr(exc, "details", {}),
                },
            )
            if client is not None:
                try:
                    if self._loop_started and hasattr(client, "loop_stop"):
                        client.loop_stop()
                except Exception:
                    pass
                try:
                    client.disconnect()
                except Exception:
                    pass
            self.connected = False
            self.client = None
            self._loop_started = False
            return False

    def _normalize_topics(self, query: dict) -> List[tuple[str, int]]:
        qos = int(query.get("qos", 0))
        if qos < 0 or qos > 2:
            raise ConfigError("qos must be between 0 and 2")
        topics = query.get("topics")
        if topics is None:
            topic = query.get("topic")
            if not topic:
                raise ConfigError("topic or topics is required")
            topics = [topic]
        if not isinstance(topics, list) or not topics:
            raise ConfigError("topics must be a non-empty list")
        normalized: List[tuple[str, int]] = []
        for item in topics:
            if isinstance(item, str):
                topic_name = item.strip()
                topic_qos = qos
            elif isinstance(item, dict):
                topic_name = str(item.get("topic", "")).strip()
                topic_qos = int(item.get("qos", qos))
            else:
                raise ConfigError("topics entries must be strings or objects")
            if not topic_name:
                raise ConfigError("topic cannot be empty")
            if "#" in topic_name and topic_name.count("#") > 1:
                raise ConfigError("topic filter may contain at most one # wildcard")
            if "#" in topic_name and not topic_name.endswith("/#") and topic_name != "#":
                raise ConfigError("# wildcard is only allowed as the final topic level")
            if "+" in topic_name:
                for level in topic_name.split("/"):
                    if "+" in level and level != "+":
                        raise ConfigError("+ wildcard must occupy an entire topic level")
            if any("\x00" in part for part in [topic_name]):
                raise ConfigError("topic cannot contain NUL bytes")
            if topic_qos < 0 or topic_qos > 2:
                raise ConfigError("topic qos must be between 0 and 2")
            normalized.append((topic_name, topic_qos))
        return normalized

    def _compile_optional_regex(self, value: Any, field_name: str):
        if value in (None, ""):
            return None
        try:
            return re.compile(str(value))
        except re.error as exc:
            raise ConfigError(f"{field_name} must be a valid regular expression") from exc

    def _normalize_read_filters(self, query: dict) -> Dict[str, Any]:
        filters: Dict[str, Any] = {
            "topic_regex": self._compile_optional_regex(query.get("topic_regex"), "topic_regex"),
            "topic_exclude_regex": self._compile_optional_regex(query.get("topic_exclude_regex"), "topic_exclude_regex"),
            "payload_contains": None,
            "json_required_keys": [],
            "json_field_equals": {},
        }

        payload_contains = query.get("payload_contains")
        if payload_contains not in (None, ""):
            payload_contains = str(payload_contains)
            if not payload_contains:
                raise ConfigError("payload_contains must not be empty")
            filters["payload_contains"] = payload_contains

        required_keys = query.get("json_required_keys", [])
        if required_keys in (None, ""):
            required_keys = []
        if not isinstance(required_keys, list):
            raise ConfigError("json_required_keys must be a list")
        normalized_required_keys = []
        for item in required_keys:
            key = str(item).strip()
            if not key:
                raise ConfigError("json_required_keys entries must not be empty")
            normalized_required_keys.append(key)
        filters["json_required_keys"] = normalized_required_keys

        field_equals = query.get("json_field_equals", {})
        if field_equals in (None, ""):
            field_equals = {}
        if not isinstance(field_equals, dict):
            raise ConfigError("json_field_equals must be an object")
        normalized_field_equals = {}
        for key, value in field_equals.items():
            path = str(key).strip()
            if not path:
                raise ConfigError("json_field_equals keys must not be empty")
            normalized_field_equals[path] = value
        filters["json_field_equals"] = normalized_field_equals
        return filters

    def _extract_json_path(self, payload: Any, path: str) -> Tuple[bool, Any]:
        current = payload
        for raw_part in path.split("."):
            part = raw_part.strip()
            if not part:
                return False, None
            if isinstance(current, list):
                if not part.isdigit():
                    return False, None
                index = int(part)
                if index < 0 or index >= len(current):
                    return False, None
                current = current[index]
                continue
            if not isinstance(current, dict) or part not in current:
                return False, None
            current = current[part]
        return True, current

    def _record_payload_text(self, payload: Any, payload_type: str) -> str:
        if payload_type in {"text", "hex", "base64"} and isinstance(payload, str):
            return payload
        if payload_type == "json":
            return json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True) if isinstance(payload, (dict, list)) else str(payload)

    def _record_matches_filters(self, record: dict, filters: Dict[str, Any]) -> bool:
        topic = str(record.get("topic", ""))
        topic_regex = filters.get("topic_regex")
        if topic_regex is not None and not topic_regex.search(topic):
            return False
        topic_exclude_regex = filters.get("topic_exclude_regex")
        if topic_exclude_regex is not None and topic_exclude_regex.search(topic):
            return False

        payload = record.get("payload")
        payload_type = str(record.get("payload_type", ""))
        payload_contains = filters.get("payload_contains")
        if payload_contains is not None and payload_contains not in self._record_payload_text(payload, payload_type):
            return False

        json_required_keys = filters.get("json_required_keys", [])
        json_field_equals = filters.get("json_field_equals", {})
        if json_required_keys or json_field_equals:
            if payload_type != "json":
                return False
            for path in json_required_keys:
                found, _value = self._extract_json_path(payload, path)
                if not found:
                    return False
            for path, expected in json_field_equals.items():
                found, value = self._extract_json_path(payload, path)
                if not found or value != expected:
                    return False
        return True

    def _decode_payload(self, payload: bytes, *, mode: str = "auto", parse_json: bool = True, max_preview_bytes: int = 128) -> tuple[Any, str]:
        mode = str(mode or "auto").lower()
        if mode not in self.VALID_PAYLOAD_MODES:
            raise ConfigError("payload_mode must be one of auto, json, text, hex, base64")
        if max_preview_bytes <= 0 or max_preview_bytes > self.MAX_PAYLOAD_PREVIEW_BYTES:
            raise ConfigError(f"payload_preview_bytes must be between 1 and {self.MAX_PAYLOAD_PREVIEW_BYTES}")
        if mode == "base64":
            return base64.b64encode(payload).decode("ascii"), "base64"
        if mode == "hex":
            return payload.hex(), "hex"
        if mode == "text":
            return payload.decode("utf-8", errors="replace"), "text"
        if mode == "json":
            try:
                return json.loads(payload.decode("utf-8")), "json"
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ReadError("payload_mode=json requires a valid UTF-8 JSON payload", details={"error": str(exc)}) from exc

        try:
            text = payload.decode("utf-8")
            if parse_json:
                try:
                    return json.loads(text), "json"
                except json.JSONDecodeError:
                    return text, "text"
            return text, "text"
        except UnicodeDecodeError:
            preview = payload[:max_preview_bytes]
            return {
                "base64": base64.b64encode(payload).decode("ascii"),
                "hex_preview": preview.hex(),
                "truncated": len(preview) != len(payload),
            }, "binary"

    def _message_to_record(self, message: Any, query: dict) -> dict:
        parse_json = bool(query.get("parse_json", True))
        payload_mode = str(query.get("payload_mode", "auto"))
        payload, payload_type = self._decode_payload(
            bytes(getattr(message, "payload", b"")),
            mode=payload_mode,
            parse_json=parse_json,
            max_preview_bytes=int(query.get("payload_preview_bytes", 128)),
        )
        return {
            "topic": getattr(message, "topic", ""),
            "qos": int(getattr(message, "qos", 0)),
            "retain": bool(getattr(message, "retain", False)),
            "duplicate": bool(getattr(message, "dup", False)),
            "mid": getattr(message, "mid", None),
            "payload": payload,
            "payload_type": payload_type,
            "payload_size_bytes": len(bytes(getattr(message, "payload", b""))),
            "received_at": self.now_iso(),
        }

    def _unsubscribe_topics(self, topics: List[tuple[str, int]]) -> None:
        try:
            if self.client is not None:
                self.client.unsubscribe([t for t, _q in topics])
        except Exception:
            pass
        finally:
            self._active_subscription = []

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source()
        topics: List[tuple[str, int]] = []
        try:
            topics = self._normalize_topics(query)
            read_filters = self._normalize_read_filters(query)
            max_messages = int(query.get("max_messages", 1))
            if max_messages <= 0 or max_messages > self.MAX_READ_MESSAGES:
                raise ConfigError(f"max_messages must be between 1 and {self.MAX_READ_MESSAGES}")
            timeout_seconds = float(query.get("read_timeout_seconds", self._read_timeout_seconds))
            if timeout_seconds <= 0:
                raise ConfigError("read_timeout_seconds must be > 0")
            include_retained = bool(query.get("include_retained", True))

            filter_metadata = {
                "topic_regex": query.get("topic_regex") or None,
                "topic_exclude_regex": query.get("topic_exclude_regex") or None,
                "payload_contains": read_filters.get("payload_contains"),
                "json_required_keys": list(read_filters.get("json_required_keys", [])),
                "json_field_equals": dict(read_filters.get("json_field_equals", {})),
            }

            if query.get("dry_run", False):
                sample_payload, payload_type = self._decode_payload(
                    b'{"value": 1, "unit": "demo"}',
                    mode=str(query.get("payload_mode", "auto")),
                    parse_json=bool(query.get("parse_json", True)),
                    max_preview_bytes=int(query.get("payload_preview_bytes", 128)),
                )
                record = {
                    "topic": topics[0][0],
                    "qos": topics[0][1],
                    "retain": False,
                    "duplicate": False,
                    "mid": 1,
                    "payload": sample_payload,
                    "payload_type": payload_type,
                    "payload_size_bytes": 28,
                    "received_at": self.now_iso(),
                }
                records = [record] if self._record_matches_filters(record, read_filters) else []
                return self.ok(
                    source,
                    "raw",
                    records,
                    {
                        "mode": "dry_run",
                        "topics": [{"topic": t, "qos": q} for t, q in topics],
                        "requested_max_messages": max_messages,
                        "received_messages": len(records),
                        "read_timeout_seconds": timeout_seconds,
                        "include_retained": bool(query.get("include_retained", True)),
                        "retained_skipped_messages": 0,
                        "applied_filters": filter_metadata,
                        "filtered_out_messages": 0 if records else 1,
                    },
                    time.time() - start,
                )

            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            self._drain_messages()
            self._subscribe_event.clear()
            self._last_subscribe_error = None
            self._active_subscription = topics
            result = self.client.subscribe(topics)
            if isinstance(result, tuple) and result and result[0] != 0:
                raise ReadError("MQTT subscribe failed", details={"result_code": result[0]})
            if not self._subscribe_event.wait(timeout=timeout_seconds):
                raise ReadError("Timed out waiting for MQTT SUBACK", details={"timeout_seconds": timeout_seconds})
            if self._last_subscribe_error:
                raise ReadError(self._last_subscribe_error["message"], details=self._last_subscribe_error["details"])

            records: List[dict] = []
            filtered_out_messages = 0
            retained_skipped_messages = 0
            deadline = time.time() + timeout_seconds
            while len(records) < max_messages and time.time() < deadline:
                remaining = max(0.01, deadline - time.time())
                try:
                    message = self._message_queue.get(timeout=remaining)
                except queue.Empty:
                    break
                if not include_retained and bool(getattr(message, "retain", False)):
                    retained_skipped_messages += 1
                    continue
                record = self._message_to_record(message, query)
                if not self._record_matches_filters(record, read_filters):
                    filtered_out_messages += 1
                    continue
                records.append(record)

            metadata = {
                "topics": [{"topic": t, "qos": q} for t, q in topics],
                "requested_max_messages": max_messages,
                "received_messages": len(records),
                "read_timeout_seconds": timeout_seconds,
                "include_retained": include_retained,
                "retained_skipped_messages": retained_skipped_messages,
                "filtered_out_messages": filtered_out_messages,
                "applied_filters": filter_metadata,
            }
            if records:
                if len(records) >= max_messages:
                    return self.ok(source, "raw", records, metadata, time.time() - start)
                return self.partial(
                    source,
                    "raw",
                    records,
                    metadata,
                    time.time() - start,
                    error={
                        "code": "read_timeout",
                        "message": "MQTT read window elapsed before collecting all requested messages",
                        "details": {"requested": max_messages, "received": len(records)},
                    },
                )

            return self.partial(
                source,
                "raw",
                [],
                metadata,
                time.time() - start,
                error={"code": "read_timeout", "message": "No MQTT messages received before timeout", "details": {"timeout_seconds": timeout_seconds}},
            )
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "exception"), details=getattr(exc, "details", {}))
        finally:
            if topics and not query.get("dry_run", False):
                self._unsubscribe_topics(topics)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source()
        try:
            if self.connected:
                summary = self._connection_summary()
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "connected",
                        "connector": self.connector_id,
                        "transport": summary["transport"],
                        "protocol": summary["protocol"],
                        "mode": summary["mode"],
                        "tls": summary["tls"],
                        "read_model": "bounded_subscribe_collect_unsubscribe",
                        "last_disconnect_reason": self._last_disconnect_reason,
                    }],
                    {
                        "connected": True,
                        "mode": self._last_connect_mode,
                        "scope": "connectivity_only",
                        "preflight": summary,
                        "supported_query_fields": self._supported_read_query_fields(),
                        "max_read_messages": self.MAX_READ_MESSAGES,
                    },
                    time.time() - start,
                )
            return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code="exception")

    def discover(self) -> list:
        summary = self._connection_summary()
        mode = "dry_run" if self._last_connect_mode == "dry_run" else ("live" if self.connected else "offline")
        return [
            {
                "mode": mode,
                "scope": "runtime_preflight",
                "read_model": "bounded_subscribe_collect_unsubscribe",
                "connection": summary,
                "supported_query_fields": self._supported_read_query_fields(),
                "max_read_messages": self.MAX_READ_MESSAGES,
                "supports_live_catalog": False,
                "supports_bounded_sampling": True,
                "notes": [
                    "Generic MQTT discover is advisory/preflight only; brokers do not expose a universal authoritative topic catalog via standard MQTT.",
                    "Use read() with explicit topic filters to perform bounded sampling against live topics.",
                    "Paho stores persistent session state only in memory; process restarts can still lose in-flight QoS 1/2 guarantees.",
                ],
            },
            {"hint": "Subscribe from on_connect when building long-lived consumers so subscriptions are restored after reconnect."},
            {"hint": "Prefer QoS 1 for telemetry that must survive transient links; use retained topics carefully for state snapshots."},
            {"hint": "For industrial deployments, enforce broker ACLs per client_id/topic prefix and rotate credentials regularly."},
            {"hint": "Use TLS on 8883 or WSS with broker certificate validation for plant-to-cloud links; only set tls_insecure for temporary diagnostics."},
        ]

    def disconnect(self) -> None:
        try:
            self._active_subscription = []
            if self.client is not None:
                try:
                    self.client.disconnect()
                finally:
                    if self._loop_started and hasattr(self.client, "loop_stop"):
                        self.client.loop_stop()
        except Exception:
            pass
        finally:
            self._loop_started = False
            super().disconnect()

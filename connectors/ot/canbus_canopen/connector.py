from __future__ import annotations

import importlib
import time
from typing import Any, Dict, List, Optional

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}
INTERFACE_ALIASES = {
    "socketcan": "socketcan",
    "socket_can": "socketcan",
    "linux": "socketcan",
    "virtual": "virtual",
    "vcan": "virtual",
    "slcan": "slcan",
    "serial": "slcan",
    "pcan": "pcan",
    "kvaser": "kvaser",
    "ixxat": "ixxat",
    "vector": "vector",
    "socketcand": "socketcand",
}
READ_MODE_ALIASES = {
    None: "raw",
    "": "raw",
    "raw": "raw",
    "frame": "raw",
    "frames": "raw",
    "can": "raw",
    "raw_can": "raw",
    "canopen": "canopen_sdo",
    "canopen_sdo": "canopen_sdo",
    "sdo": "canopen_sdo",
    "canopen_batch": "canopen_batch",
    "sdo_batch": "canopen_batch",
    "batch": "canopen_batch",
}
SDO_DATATYPES = {"bytes", "hex", "ascii", "utf-8", "utf8", "bool", "uint8", "uint16", "uint32", "uint64", "int8", "int16", "int32", "int64"}
PROFILE_ALLOWED_KEYS = {
    "mode", "requests", "node_id", "index", "subindex", "datatype", "encoding", "name", "timeout_seconds",
    "max_messages", "arbitration_id", "arbitration_ids", "extended", "can_filters", "domain", "decode_ascii",
}


class CanBusLiveClient:
    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self.can_module = None
        self.canopen_module = None
        self.bus = None
        self.network = None

    def open(self) -> Dict[str, Any]:
        try:
            self.can_module = importlib.import_module("can")
        except ImportError as exc:
            raise ConfigError(
                "Live CAN connectivity requires python-can. Install it to use socketcan/virtual/slcan/pcan/kvaser backends."
            ) from exc

        kwargs = {
            "interface": self.config["interface"],
            "channel": self.config["channel"],
            "receive_own_messages": self.config["receive_own_messages"],
            "ignore_config": True,
        }
        if self.config.get("bitrate") is not None:
            kwargs["bitrate"] = self.config["bitrate"]
        if self.config.get("fd"):
            kwargs["fd"] = True
        if self.config.get("can_filters"):
            kwargs["can_filters"] = self.config["can_filters"]
        extra = self.config.get("interface_kwargs") or {}
        if isinstance(extra, dict):
            kwargs.update(extra)
        self.bus = self.can_module.Bus(**kwargs)
        return self.describe_bus()

    def close(self) -> None:
        try:
            if self.network is not None:
                self.network.disconnect()
        except Exception:
            pass
        finally:
            self.network = None
        try:
            if self.bus is not None:
                shutdown = getattr(self.bus, "shutdown", None)
                if callable(shutdown):
                    shutdown()
        finally:
            self.bus = None

    def describe_bus(self) -> Dict[str, Any]:
        info = {
            "interface": self.config["interface"],
            "channel": self.config["channel"],
            "bitrate": self.config.get("bitrate"),
            "receive_own_messages": self.config["receive_own_messages"],
            "fd": self.config.get("fd", False),
        }
        if self.can_module is not None:
            info["python_can_version"] = getattr(self.can_module, "__version__", "unknown")
        if self.bus is not None:
            info["channel_info"] = getattr(self.bus, "channel_info", None)
            state = getattr(self.bus, "state", None)
            info["bus_state"] = None if state is None else str(state)
            protocol = getattr(self.bus, "protocol", None)
            if protocol is not None:
                info["protocol"] = str(protocol)
        return info

    def healthcheck(self) -> Dict[str, Any]:
        if self.bus is None:
            raise ConfigError("CAN bus is not open")
        return {"status": "ok", **self.describe_bus()}

    def recv_messages(self, *, timeout_seconds: float, max_messages: int) -> List[Dict[str, Any]]:
        if self.bus is None:
            raise ConfigError("CAN bus is not open")
        deadline = time.time() + max(timeout_seconds, 0.0)
        messages: List[Dict[str, Any]] = []
        while len(messages) < max_messages:
            remaining = max(0.0, deadline - time.time())
            if timeout_seconds == 0 and messages:
                break
            msg = self.bus.recv(remaining if timeout_seconds != 0 else 0.0)
            if msg is None:
                break
            messages.append(
                {
                    "timestamp": getattr(msg, "timestamp", None),
                    "arbitration_id": int(getattr(msg, "arbitration_id", 0)),
                    "is_extended_id": bool(getattr(msg, "is_extended_id", False)),
                    "is_remote_frame": bool(getattr(msg, "is_remote_frame", False)),
                    "is_error_frame": bool(getattr(msg, "is_error_frame", False)),
                    "dlc": int(getattr(msg, "dlc", len(getattr(msg, "data", b"")))),
                    "data": list(bytes(getattr(msg, "data", b""))),
                    "data_hex": bytes(getattr(msg, "data", b"")).hex(),
                    "channel": getattr(msg, "channel", self.config["channel"]),
                }
            )
            if timeout_seconds == 0:
                break
        return messages

    def _ensure_canopen(self):
        if self.canopen_module is None:
            try:
                self.canopen_module = importlib.import_module("canopen")
            except ImportError as exc:
                raise ConfigError(
                    "CANopen operations require the optional canopen package in addition to python-can."
                ) from exc
        if self.bus is None:
            raise ConfigError("CAN bus is not open")
        if self.network is None:
            self.network = self.canopen_module.Network(self.bus)
        return self.network

    def scan_canopen(self, *, search_duration_seconds: float) -> List[int]:
        network = self._ensure_canopen()
        network.scanner.search()
        time.sleep(max(0.0, search_duration_seconds))
        return sorted(int(node_id) for node_id in set(network.scanner.nodes))

    def sdo_read(self, *, node_id: int, index: int, subindex: int = 0, object_dictionary: Optional[str] = None) -> Dict[str, Any]:
        network = self._ensure_canopen()
        node = network.add_node(node_id, object_dictionary)
        payload = bytes(node.sdo.upload(index, subindex))
        result = {
            "node_id": node_id,
            "index": index,
            "subindex": subindex,
            "raw_bytes": list(payload),
            "raw_hex": payload.hex(),
            "size": len(payload),
        }
        if object_dictionary:
            result["object_dictionary"] = object_dictionary
        return result


class CanbusCanopenConnector(BaseConnector):
    connector_id = "canbus_canopen"
    auth_type = "linked"
    category = "ot"
    timeout_seconds = 10
    max_retries = 2

    client_factory = CanBusLiveClient

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._last_connect_error: Optional[Dict[str, Any]] = None

    def connect(self, config: dict) -> bool:
        self.disconnect()
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])
            self.config = normalized
            self._last_connect_error = None

            source = self.source(
                host=normalized["channel"],
                source_type="can_bus",
                vendor=str(normalized.get("vendor") or "generic"),
                extra={
                    "protocol": "can",
                    "interface": normalized["interface"],
                    "channel": normalized["channel"],
                    "bitrate": normalized.get("bitrate"),
                    "canopen_enabled": normalized["canopen_enabled"],
                },
            )

            if normalized["dry_run"]:
                self.client = {"mode": "dry_run", "config": normalized}
                self.connected = True
                log_event("info", "canbus_canopen.connect.dry_run", connector=self.connector_id, source=source)
                return True

            client = self._build_client(normalized)
            bus_info, meta = self.with_retry(lambda: client.open())
            self.client = client
            self.connected = True
            log_event(
                "info",
                "canbus_canopen.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
                bus_info=bus_info,
            )
            return True
        except Exception as exc:
            self._last_connect_error = self._error_payload(exc)
            log_event(
                "error",
                "canbus_canopen.connect.failed",
                connector=self.connector_id,
                error=self._last_connect_error,
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        client = self.client
        if client and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="can_bus", vendor="generic", extra={"protocol": "can"})
        try:
            effective = self._apply_profile(query)
            mode = self._normalize_mode(effective.get("mode"))
            if mode == "canopen_batch" or effective.get("requests") is not None:
                payload = self._read_canopen_batch(effective, source, start)
            elif mode == "canopen_sdo" or any(k in effective for k in ("node_id", "index")):
                payload = self._read_canopen_single(effective, source, start)
            else:
                payload = self._read_raw(effective, source, start)
            log_event(
                "info",
                "canbus_canopen.read.ok",
                connector=self.connector_id,
                source=source,
                mode=mode,
                elapsed_seconds=payload["elapsed_seconds"],
            )
            return payload
        except Exception as exc:
            error = self._error_payload(exc)
            log_event(
                "error",
                "canbus_canopen.read.failed",
                connector=self.connector_id,
                source=source,
                error=error,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="can_bus", vendor="generic", extra={"protocol": "can"})
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "interface": self.config.get("interface"),
                        "channel": self.config.get("channel"),
                        "canopen_enabled": self.config.get("canopen_enabled"),
                    }],
                    {
                        "mode": "dry_run",
                        "profiles": sorted(self.config.get("profiles", {}).keys()),
                        "recommended_live_interface": "socketcan",
                        "local_test_interface": "virtual",
                        "addressing": self._addressing_summary(),
                        "preflight_summary": self._preflight_summary("dry_run"),
                    },
                    time.time() - start,
                )
            if not self.connected or self.client is None:
                details = self._last_connect_error or {}
                return self.fail(source, details.get("message", "Connection test failed"), time.time() - start, code=details.get("code", "connect_failed"), details=details.get("details"))
            health, meta = self.with_retry(lambda: self.client.healthcheck())
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "interface": self.config.get("interface"),
                    "channel": self.config.get("channel"),
                    "health": health.get("status", "ok"),
                }],
                {
                    **health,
                    **meta,
                    "profiles": sorted(self.config.get("profiles", {}).keys()),
                    "canopen_enabled": self.config.get("canopen_enabled"),
                    "addressing": self._addressing_summary(),
                    "preflight_summary": self._preflight_summary("live"),
                },
                time.time() - start,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="can_bus", vendor="generic", extra={"protocol": "can"})
        items: List[dict] = [
            {
                "type": "notes",
                "source": source,
                "relation": [
                    "This connector covers realistic Linux-first CAN access through python-can, with SocketCAN as the preferred production path and the python-can virtual backend for local tests.",
                    "Raw CAN does not expose a self-describing browse model. Discovery can reveal local connector capabilities and optionally observed CANopen node IDs, but not semantic signal names or vendor frame meaning.",
                    "CANopen support here is limited to node scan and SDO reads of already-known object dictionary indexes. PDO decoding, NMT orchestration and device-specific engineering meaning still depend on the target device and dictionary.",
                ],
            },
            {
                "type": "supported_interfaces",
                "preferred": "socketcan",
                "local_test": "virtual",
                "other_python_can_backends": ["slcan", "pcan", "kvaser", "ixxat", "vector", "socketcand"],
            },
            {
                "type": "preflight",
                "summary": self._preflight_summary("dry_run" if self.config.get("dry_run") else "live"),
            },
            {
                "type": "supported_read_modes",
                "items": ["raw", "canopen_sdo", "canopen_batch"],
            },
            {
                "type": "profiles",
                "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
                "note": "Profiles package known frame filters or CANopen SDO requests for repeatable reads.",
            },
            {
                "type": "limitations",
                "items": [
                    "No claim of automatic semantic decoding for arbitrary CAN IDs without a DBC, vendor spec or agreed frame map.",
                    "No claim of bus bitrate autodetection or reliable plant-wide inventory from raw CAN alone.",
                    "Real validation still requires a live interface, correct bitrate, bus wiring/termination and real traffic or real CANopen nodes.",
                ],
            },
        ]
        if self.config:
            items.append(
                {
                    "type": "configuration",
                    "interface": self.config.get("interface"),
                    "channel": self.config.get("channel"),
                    "bitrate": self.config.get("bitrate"),
                    "receive_own_messages": self.config.get("receive_own_messages"),
                    "canopen_enabled": self.config.get("canopen_enabled"),
                    "default_read_timeout_seconds": self.config.get("read_timeout_seconds"),
                }
            )
        if self.config.get("dry_run"):
            items.append(
                {
                    "type": "dry_run_preview",
                    "items": [
                        {"arbitration_id": 0x181, "data_hex": "0102030405060708", "is_extended_id": False},
                        {"node_id": 5, "index": 0x1000, "subindex": 0, "raw_hex": "12345678"},
                    ],
                }
            )
        elif self.connected and self.client is not None and hasattr(self.client, "describe_bus"):
            try:
                items.append({"type": "bus", **self.client.describe_bus()})
            except Exception:
                pass
        if self.connected and self.client is not None and self.config.get("canopen_enabled") and hasattr(self.client, "scan_canopen"):
            try:
                nodes = self.client.scan_canopen(search_duration_seconds=float(self.config.get("discover_scan_duration_seconds", 0.05)))
                items.append({"type": "canopen_nodes", "node_ids": nodes, "count": len(nodes)})
            except Exception as exc:
                items.append({"type": "canopen_nodes", "status": "unavailable", "message": str(exc)})
        return items

    def _build_client(self, config: Dict[str, Any]):
        factory = self.client_factory or CanBusLiveClient
        return factory(config)

    def _preflight_summary(self, mode: str) -> Dict[str, Any]:
        return {
            "mode": mode,
            "executed": True,
            "connected": bool(self.connected and self.client) if mode == "live" else bool(self.config.get("dry_run", False)),
            "interface": self.config.get("interface"),
            "channel": self.config.get("channel"),
            "bitrate": self.config.get("bitrate"),
            "fd": self.config.get("fd"),
            "canopen_enabled": self.config.get("canopen_enabled"),
            "profile_count": len(self.config.get("profiles", {})),
            "limitations": [
                "Raw CAN is not self-describing and does not provide a universal browse model.",
                "Real validation still depends on a live bus, correct bitrate and real traffic or CANopen nodes.",
            ],
        }

    def _addressing_summary(self) -> Dict[str, Any]:
        return {
            "interface": self.config.get("interface"),
            "channel": self.config.get("channel"),
            "bitrate": self.config.get("bitrate"),
            "fd": self.config.get("fd"),
            "can_filters": self.config.get("can_filters"),
            "object_dictionary": self.config.get("object_dictionary"),
        }

    def _query_trace(self, query: Dict[str, Any], *, mode: str) -> Dict[str, Any]:
        trace: Dict[str, Any] = {
            "mode": mode,
            "profile": query.get("profile"),
            "timeout_seconds": query.get("timeout_seconds", self.config.get("read_timeout_seconds")),
        }
        for key in ("max_messages", "arbitration_id", "arbitration_ids", "extended", "node_id", "index", "subindex", "datatype"):
            if key in query:
                trace[key] = query.get(key)
        if isinstance(query.get("requests"), list):
            trace["request_count"] = len(query.get("requests") or [])
        if query.get("can_filters") is not None:
            trace["filters"] = self._sanitize_for_log(query.get("can_filters"))
        return trace

    def _read_raw(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        timeout_seconds = self._coerce_float(query.get("timeout_seconds", self.config.get("read_timeout_seconds", self.timeout_seconds)), field="timeout_seconds", minimum=0.0)
        max_messages = self._coerce_int(query.get("max_messages", 1), field="max_messages", minimum=1, maximum=1000)
        domain = self._normalize_domain(query.get("domain", "raw"))
        filters = self._normalize_runtime_filters(query)
        decode_ascii = self._coerce_bool(query.get("decode_ascii", False), field="decode_ascii")

        if query.get("dry_run", self.config.get("dry_run", False)):
            records = []
            for i in range(max_messages):
                data = [i + 1, i + 2, i + 3, i + 4]
                records.append(self._frame_record({
                    "timestamp": time.time(),
                    "arbitration_id": 0x180 + i,
                    "is_extended_id": False,
                    "is_remote_frame": False,
                    "is_error_frame": False,
                    "dlc": len(data),
                    "data": data,
                    "data_hex": bytes(data).hex(),
                    "channel": self.config.get("channel", "virtual-test"),
                }, decode_ascii=decode_ascii, quality="simulated"))
            return self.ok(source, domain, records, {"mode": "dry_run", "read_mode": "raw", "message_count": len(records), "record_count": len(records), "filters": filters, "query_trace": self._query_trace(query, mode="raw"), "preflight_summary": self._preflight_summary("dry_run"), "addressing": self._addressing_summary()}, time.time() - start)

        messages = self._recv_with_reconnect(timeout_seconds=timeout_seconds, max_messages=max_messages)
        filtered = [m for m in messages if self._matches_filters(m, filters)]
        records = [self._frame_record(m, decode_ascii=decode_ascii, quality="good") for m in filtered]
        return self.ok(
            source,
            domain,
            records,
            {
                "mode": "live",
                "read_mode": "raw",
                "requested_max_messages": max_messages,
                "received_messages": len(messages),
                "returned_messages": len(records),
                "record_count": len(records),
                "filters": filters,
                "query_trace": self._query_trace(query, mode="raw"),
                "preflight_summary": self._preflight_summary("live"),
                "addressing": self._addressing_summary(),
            },
            time.time() - start,
        )

    def _read_canopen_single(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        request = self._normalize_sdo_request(query)
        if query.get("dry_run", self.config.get("dry_run", False)):
            raw = bytes([0x11, 0x22, 0x33, 0x44])
            record = self._sdo_record(request, raw, simulated=True)
            return self.ok(source, request["domain"], [record], {"mode": "dry_run", "read_mode": "canopen_sdo", "record_count": 1, "query_trace": self._query_trace(query, mode="canopen_sdo"), "preflight_summary": self._preflight_summary("dry_run"), "addressing": self._addressing_summary()}, time.time() - start)
        self._ensure_live_canopen()
        result = self._sdo_read_with_reconnect(request)
        record = self._sdo_record(request, bytes.fromhex(result["raw_hex"]) if result.get("raw_hex") else bytes(result.get("raw_bytes", [])))
        return self.ok(source, request["domain"], [record], {"mode": "live", "read_mode": "canopen_sdo", "object_dictionary": request.get("object_dictionary"), "record_count": 1, "query_trace": self._query_trace(query, mode="canopen_sdo"), "preflight_summary": self._preflight_summary("live"), "addressing": self._addressing_summary()}, time.time() - start)

    def _read_canopen_batch(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        requests = query.get("requests")
        if not isinstance(requests, list) or not requests:
            raise ConfigError("requests must be a non-empty list for canopen_batch mode")
        normalized = [self._normalize_sdo_request(item) for item in requests]
        if query.get("dry_run", self.config.get("dry_run", False)):
            records = [self._sdo_record(item, bytes([index + 1, index + 2]), simulated=True) for index, item in enumerate(normalized)]
            domain = records[0]["domain"] if records and all(r["domain"] == records[0]["domain"] for r in records) else "raw"
            return self.ok(source, domain, records, {"mode": "dry_run", "read_mode": "canopen_batch", "request_count": len(records), "record_count": len(records), "query_trace": self._query_trace(query, mode="canopen_batch"), "preflight_summary": self._preflight_summary("dry_run"), "addressing": self._addressing_summary()}, time.time() - start)
        self._ensure_live_canopen()
        records = []
        issues = []
        for item in normalized:
            try:
                result = self._sdo_read_with_reconnect(item)
                records.append(self._sdo_record(item, bytes.fromhex(result["raw_hex"]) if result.get("raw_hex") else bytes(result.get("raw_bytes", []))))
            except Exception as exc:
                issues.append({"request": self._sanitize_for_log(item), "error": self._error_payload(exc)})
        domain = records[0]["domain"] if records and all(r["domain"] == records[0]["domain"] for r in records) else "raw"
        elapsed = time.time() - start
        metadata = {"mode": "live", "read_mode": "canopen_batch", "request_count": len(normalized), "success_count": len(records), "issue_count": len(issues), "record_count": len(records), "query_trace": self._query_trace(query, mode="canopen_batch"), "preflight_summary": self._preflight_summary("live"), "addressing": self._addressing_summary()}
        if records and issues:
            return self.partial(source, domain, records, metadata, elapsed, error={"code": "partial_read", "message": "Some CANopen SDO reads failed", "details": {"issues": issues}})
        if issues:
            first = issues[0]["error"]
            return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
        return self.ok(source, domain, records, metadata, elapsed)

    def _recv_with_reconnect(self, *, timeout_seconds: float, max_messages: int) -> List[Dict[str, Any]]:
        self._ensure_live_client()

        def _do_recv():
            return self.client.recv_messages(timeout_seconds=timeout_seconds, max_messages=max_messages)

        try:
            messages, _meta = self.with_retry(_do_recv)
            return self._validate_message_list(messages)
        except Exception as exc:
            if not is_transient_exception(exc):
                raise
            self._reconnect()
            messages, _meta = self.with_retry(_do_recv)
            return self._validate_message_list(messages)

    def _sdo_read_with_reconnect(self, request: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_live_canopen()

        def _do_read():
            return self.client.sdo_read(
                node_id=request["node_id"],
                index=request["index"],
                subindex=request["subindex"],
                object_dictionary=request.get("object_dictionary"),
            )

        try:
            result, _meta = self.with_retry(_do_read)
            return self._validate_sdo_result(result)
        except Exception as exc:
            if not is_transient_exception(exc):
                raise
            self._reconnect()
            result, _meta = self.with_retry(_do_read)
            return self._validate_sdo_result(result)

    def _validate_message_list(self, payload: Any) -> List[Dict[str, Any]]:
        if not isinstance(payload, list):
            raise ReadError("CAN client must return a list of messages")
        normalized = []
        for item in payload:
            if not isinstance(item, dict):
                raise ReadError("Each CAN message must be an object")
            normalized.append(item)
        return normalized

    def _validate_sdo_result(self, result: Any) -> Dict[str, Any]:
        if not isinstance(result, dict):
            raise ReadError("CANopen client must return an object for SDO reads")
        if "raw_hex" not in result and "raw_bytes" not in result:
            raise ReadError("CANopen SDO result must include raw_hex or raw_bytes")
        return result

    def _ensure_live_client(self) -> None:
        if self.config.get("dry_run"):
            raise ConfigError("Live client is not available in dry_run mode")
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _ensure_live_canopen(self) -> None:
        self._ensure_live_client()
        if not self.config.get("canopen_enabled"):
            raise ConfigError("Enable canopen_enabled in connector config to use CANopen operations")

    def _reconnect(self) -> None:
        if not self.config:
            raise ConfigError("No saved configuration to reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        log_event("warning", "canbus_canopen.reconnect.attempt", connector=self.connector_id, source=self._last_source)
        self.disconnect()
        if not self.connect(reconnect_config):
            raise TransientConnectionError("Reconnection to CAN bus failed", details={"source": self._last_source})

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", self.config.get("dry_run", False)), field="dry_run")
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profiles = self.config.get("profiles", {}) if self.config else {}
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        merged["dry_run"] = self._coerce_bool(merged.get("dry_run", self.config.get("dry_run", False)), field="dry_run")
        return merged

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["interface"] = self._normalize_interface(normalized.get("interface", "socketcan"))
        normalized["channel"] = self._required_string(normalized.get("channel"), field="channel")
        normalized["vendor"] = str(normalized.get("vendor") or "generic")
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["receive_own_messages"] = self._coerce_bool(normalized.get("receive_own_messages", False), field="receive_own_messages")
        normalized["fd"] = self._coerce_bool(normalized.get("fd", False), field="fd")
        normalized["canopen_enabled"] = self._coerce_bool(normalized.get("canopen_enabled", False), field="canopen_enabled")
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.0)
        normalized["discover_scan_duration_seconds"] = self._coerce_float(normalized.get("discover_scan_duration_seconds", 0.05), field="discover_scan_duration_seconds", minimum=0.0)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 2.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["bitrate"] = self._coerce_optional_int(normalized.get("bitrate"), field="bitrate", minimum=1)
        normalized["can_filters"] = self._normalize_can_filters(normalized.get("can_filters"))
        normalized["interface_kwargs"] = self._normalize_optional_dict(normalized.get("interface_kwargs"), field="interface_kwargs")
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        if normalized.get("object_dictionary") not in (None, ""):
            normalized["object_dictionary"] = self._required_string(normalized.get("object_dictionary"), field="object_dictionary")
        else:
            normalized["object_dictionary"] = None
        return normalized

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        profiles: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - PROFILE_ALLOWED_KEYS)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            profiles[str(name)] = dict(profile)
        return profiles

    def _normalize_mode(self, value: Any) -> str:
        key = None if value is None else str(value).strip().lower()
        normalized = READ_MODE_ALIASES.get(key)
        if not normalized:
            raise ConfigError("mode must be one of: raw, canopen_sdo, canopen_batch")
        return normalized

    def _normalize_interface(self, value: Any) -> str:
        raw = str(value or "socketcan").strip().lower().replace("-", "_")
        normalized = INTERFACE_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("interface must be one of: socketcan, virtual, slcan, pcan, kvaser, ixxat, vector, socketcand")
        return normalized

    def _normalize_domain(self, value: Any) -> str:
        text = str(value or "raw").strip().lower()
        if text not in DOMAIN_VALUES:
            raise ConfigError("domain must be one of: raw, production, maintenance, energy, quality")
        return text

    def _normalize_runtime_filters(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        explicit = query.get("can_filters")
        if explicit is not None:
            return self._normalize_can_filters(explicit)
        if query.get("arbitration_ids") is not None:
            ids = query.get("arbitration_ids")
            if not isinstance(ids, list) or not ids:
                raise ConfigError("arbitration_ids must be a non-empty list")
            extended = self._coerce_optional_bool(query.get("extended"), field="extended")
            return [{"arbitration_id": self._parse_int(item, field="arbitration_id"), "extended": extended} for item in ids]
        if query.get("arbitration_id") is not None:
            return [{"arbitration_id": self._parse_int(query.get("arbitration_id"), field="arbitration_id"), "extended": self._coerce_optional_bool(query.get("extended"), field="extended")}]
        return list(self.config.get("can_filters", []))

    def _normalize_can_filters(self, value: Any) -> List[Dict[str, Any]]:
        if value in (None, "", []):
            return []
        if not isinstance(value, list):
            raise ConfigError("can_filters must be a list")
        out: List[Dict[str, Any]] = []
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                raise ConfigError(f"can_filters[{index}] must be an object")
            if "arbitration_id" in item:
                out.append({
                    "arbitration_id": self._parse_int(item.get("arbitration_id"), field=f"can_filters[{index}].arbitration_id"),
                    "extended": self._coerce_optional_bool(item.get("extended"), field=f"can_filters[{index}].extended"),
                })
                continue
            if "can_id" not in item or "can_mask" not in item:
                raise ConfigError(f"can_filters[{index}] must contain either arbitration_id or can_id+can_mask")
            out.append({
                "can_id": self._parse_int(item.get("can_id"), field=f"can_filters[{index}].can_id"),
                "can_mask": self._parse_int(item.get("can_mask"), field=f"can_filters[{index}].can_mask"),
                "extended": self._coerce_optional_bool(item.get("extended"), field=f"can_filters[{index}].extended"),
            })
        return out

    def _normalize_sdo_request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ConfigError("CANopen request must be an object")
        node_id = self._coerce_int(payload.get("node_id"), field="node_id", minimum=1, maximum=127)
        index = self._parse_int(payload.get("index"), field="index")
        if index < 0 or index > 0xFFFF:
            raise ConfigError("index must be between 0x0000 and 0xFFFF")
        subindex = self._parse_int(payload.get("subindex", 0), field="subindex")
        if subindex < 0 or subindex > 0xFF:
            raise ConfigError("subindex must be between 0 and 255")
        datatype = str(payload.get("datatype", "hex")).strip().lower()
        if datatype not in SDO_DATATYPES:
            raise ConfigError(f"Unsupported CANopen datatype: {datatype}")
        object_dictionary = payload.get("object_dictionary", self.config.get("object_dictionary"))
        if object_dictionary not in (None, ""):
            object_dictionary = self._required_string(object_dictionary, field="object_dictionary")
        else:
            object_dictionary = None
        return {
            "name": str(payload.get("name") or f"node{node_id}_{index:04x}_{subindex:02x}"),
            "node_id": node_id,
            "index": index,
            "subindex": subindex,
            "datatype": datatype,
            "encoding": str(payload.get("encoding", "utf-8")),
            "object_dictionary": object_dictionary,
            "domain": self._normalize_domain(payload.get("domain", "raw")),
        }

    def _matches_filters(self, message: Dict[str, Any], filters: List[Dict[str, Any]]) -> bool:
        if not filters:
            return True
        arbitration_id = int(message.get("arbitration_id", 0))
        extended = bool(message.get("is_extended_id", False))
        for rule in filters:
            expected_extended = rule.get("extended")
            if expected_extended is not None and expected_extended is not extended:
                continue
            if "arbitration_id" in rule:
                if arbitration_id == int(rule["arbitration_id"]):
                    return True
                continue
            if (arbitration_id & int(rule["can_mask"])) == (int(rule["can_id"]) & int(rule["can_mask"])):
                return True
        return False

    def _frame_record(self, message: Dict[str, Any], *, decode_ascii: bool, quality: str) -> Dict[str, Any]:
        data = list(message.get("data") or [])
        record = {
            "timestamp": message.get("timestamp"),
            "arbitration_id": int(message.get("arbitration_id", 0)),
            "arbitration_id_hex": f"0x{int(message.get('arbitration_id', 0)):X}",
            "is_extended_id": bool(message.get("is_extended_id", False)),
            "is_remote_frame": bool(message.get("is_remote_frame", False)),
            "is_error_frame": bool(message.get("is_error_frame", False)),
            "dlc": int(message.get("dlc", len(data))),
            "data": data,
            "data_hex": str(message.get("data_hex") or bytes(data).hex()),
            "channel": message.get("channel", self.config.get("channel")),
            "quality": quality,
        }
        if decode_ascii:
            try:
                record["ascii"] = bytes(data).decode("ascii").rstrip("\x00 ")
            except Exception:
                record["ascii"] = None
        return record

    def _sdo_record(self, request: Dict[str, Any], raw: bytes, simulated: bool = False) -> Dict[str, Any]:
        decoded = self._decode_sdo_value(raw, request["datatype"], request.get("encoding", "utf-8"))
        record = {
            "name": request["name"],
            "node_id": request["node_id"],
            "index": request["index"],
            "index_hex": f"0x{request['index']:04X}",
            "subindex": request["subindex"],
            "datatype": request["datatype"],
            "value": decoded,
            "raw": list(raw),
            "raw_hex": raw.hex(),
            "decoded": decoded,
            "quality": "simulated" if simulated else "good",
            "domain": request["domain"],
        }
        if request.get("object_dictionary"):
            record["object_dictionary"] = request["object_dictionary"]
        return record

    def _decode_sdo_value(self, raw: bytes, datatype: str, encoding: str) -> Any:
        if datatype == "bytes":
            return list(raw)
        if datatype == "hex":
            return raw.hex()
        if datatype in {"ascii", "utf-8", "utf8"}:
            codec = "ascii" if datatype == "ascii" else encoding or "utf-8"
            return raw.decode(codec, errors="replace").rstrip("\x00 ")
        if datatype == "bool":
            return bool(raw[0]) if raw else False
        if datatype.startswith("uint"):
            bits = int(datatype.replace("uint", ""))
            expected = bits // 8
            padded = raw[:expected].ljust(expected, b"\x00")
            return int.from_bytes(padded, byteorder="little", signed=False)
        if datatype.startswith("int"):
            bits = int(datatype.replace("int", ""))
            expected = bits // 8
            padded = raw[:expected].ljust(expected, b"\x00")
            return int.from_bytes(padded, byteorder="little", signed=True)
        raise ConfigError(f"Unsupported CANopen datatype: {datatype}")

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        code = getattr(exc, "code", None) or "connector_error"
        message = str(exc) or exc.__class__.__name__
        if message == "Connector is not connected":
            code = "not_connected"
        return {"code": code, "message": message, "details": getattr(exc, "details", {}) or {"exception_type": exc.__class__.__name__}}

    def _sanitize_for_log(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {str(k): self._sanitize_for_log(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        return value

    def _normalize_optional_dict(self, value: Any, *, field: str) -> Dict[str, Any]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError(f"{field} must be an object")
        return dict(value)

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "y", "on"}:
                return True
            if lowered in {"false", "0", "no", "n", "off", ""}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_optional_bool(self, value: Any, *, field: str) -> Optional[bool]:
        if value in (None, ""):
            return None
        return self._coerce_bool(value, field=field)

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
        try:
            out = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and out > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return out

    def _coerce_optional_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> Optional[int]:
        if value in (None, ""):
            return None
        return self._coerce_int(value, field=field, minimum=minimum, maximum=maximum)

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return out

    def _required_string(self, value: Any, *, field: str) -> str:
        text = None if value in (None, "") else str(value).strip()
        if not text:
            raise ConfigError(f"{field} is required")
        return text

    def _parse_int(self, value: Any, *, field: str) -> int:
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            text = value.strip().lower()
            base = 16 if text.startswith("0x") else 10
            try:
                return int(text, base)
            except ValueError as exc:
                raise ConfigError(f"{field} must be an integer or hex string") from exc
        return self._coerce_int(value, field=field)

from __future__ import annotations

import json
import math
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception

TYPE_ALIASES = {
    "single_point": "M_SP_NA_1",
    "single": "M_SP_NA_1",
    "sp": "M_SP_NA_1",
    "double_point": "M_DP_NA_1",
    "double": "M_DP_NA_1",
    "dp": "M_DP_NA_1",
    "step_position": "M_ST_NA_1",
    "step": "M_ST_NA_1",
    "bitstring32": "M_BO_NA_1",
    "bitstring": "M_BO_NA_1",
    "bo": "M_BO_NA_1",
    "normalized": "M_ME_NA_1",
    "normalized_measurement": "M_ME_NA_1",
    "scaled": "M_ME_NB_1",
    "scaled_measurement": "M_ME_NB_1",
    "short_float": "M_ME_NC_1",
    "float": "M_ME_NC_1",
    "float32": "M_ME_NC_1",
    "measured": "M_ME_NC_1",
    "counter": "M_IT_NA_1",
    "integrated_total": "M_IT_NA_1",
    "it": "M_IT_NA_1",
    "single_point_cp56time2a": "M_SP_TB_1",
    "double_point_cp56time2a": "M_DP_TB_1",
    "step_position_cp56time2a": "M_ST_TB_1",
    "bitstring32_cp56time2a": "M_BO_TB_1",
    "normalized_cp56time2a": "M_ME_TD_1",
    "scaled_cp56time2a": "M_ME_TE_1",
    "short_float_cp56time2a": "M_ME_TF_1",
    "counter_cp56time2a": "M_IT_TB_1",
    "M_SP_NA_1": "M_SP_NA_1",
    "M_DP_NA_1": "M_DP_NA_1",
    "M_ST_NA_1": "M_ST_NA_1",
    "M_BO_NA_1": "M_BO_NA_1",
    "M_ME_NA_1": "M_ME_NA_1",
    "M_ME_NB_1": "M_ME_NB_1",
    "M_ME_NC_1": "M_ME_NC_1",
    "M_IT_NA_1": "M_IT_NA_1",
    "M_SP_TB_1": "M_SP_TB_1",
    "M_DP_TB_1": "M_DP_TB_1",
    "M_ST_TB_1": "M_ST_TB_1",
    "M_BO_TB_1": "M_BO_TB_1",
    "M_ME_TD_1": "M_ME_TD_1",
    "M_ME_TE_1": "M_ME_TE_1",
    "M_ME_TF_1": "M_ME_TF_1",
    "M_IT_TB_1": "M_IT_TB_1",
}

SUPPORTED_TYPES = {
    "M_SP_NA_1",
    "M_DP_NA_1",
    "M_ST_NA_1",
    "M_BO_NA_1",
    "M_ME_NA_1",
    "M_ME_NB_1",
    "M_ME_NC_1",
    "M_IT_NA_1",
    "M_SP_TB_1",
    "M_DP_TB_1",
    "M_ST_TB_1",
    "M_BO_TB_1",
    "M_ME_TD_1",
    "M_ME_TE_1",
    "M_ME_TF_1",
    "M_IT_TB_1",
}

INIT_ALIASES = {
    "all": "ALL",
    "interrogation": "INTERROGATION",
    "general_interrogation": "INTERROGATION",
    "counter_interrogation": "COUNTER_INTERROGATION",
    "counter": "COUNTER_INTERROGATION",
    "none": "NONE",
}

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}
ALLOWED_PROFILE_KEYS = {
    "common_address",
    "name",
    "requests",
    "points",
    "domain",
    "dry_run",
    "asdu_type",
    "type",
    "io_address",
    "ioa",
    "report_ms",
    "scale",
    "offset",
    "engineering_unit",
    "interrogation",
    "counter_interrogation",
}


class IEC104LiveClient:
    """Thin IEC 60870-5-104 master/client adapter.

    Repo-facing connector logic stays pure Python and fully testable locally.
    The live protocol runtime is intentionally isolated behind this boundary.

    Practical target covered here:
    - IEC 104 client/master style polling against known stations/common addresses
    - known IOA + ASDU type reads
    - optional interrogation / counter interrogation health checks

    Explicitly not claimed here:
    - automatic discovery of unknown IOAs/ASDU maps
    - control/write commands
    - TLS/security project hardening in this repo
    - field validation against real RTUs/telecontrol endpoints
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self._c104 = None
        self._client = None
        self._connection = None
        self._station = None
        self._points: Dict[Tuple[int, str], Any] = {}
        self._opened = False

    def open(self) -> None:
        try:
            import c104  # type: ignore
        except Exception as exc:
            raise ConfigError(
                "Live IEC 104 connectivity requires the c104 Python package (Fraunhofer iec104-python, built on lib60870-C) in the runtime environment. "
                "Local connector logic is implemented, but real sessions still depend on installing and validating that runtime."
            ) from exc

        self._c104 = c104
        self._client = c104.Client(
            tick_rate_ms=int(self.config.get("tick_rate_ms", 100)),
            command_timeout_ms=int(self.config.get("command_timeout_ms", 5000)),
        )
        init_mode = getattr(c104.Init, str(self.config.get("init_mode", "INTERROGATION")))
        connection = self._client.add_connection(
            ip=str(self.config["host"]),
            port=int(self.config.get("port", 2404)),
            init=init_mode,
        )
        if connection is None:
            raise PermanentConnectionError("Unable to create IEC 104 connection object")
        station = connection.add_station(common_address=int(self.config["common_address"]))
        if station is None:
            raise PermanentConnectionError("Unable to create IEC 104 station object")

        self._connection = connection
        self._station = station
        self._client.start()
        if hasattr(connection, "connect"):
            connection.connect()
        self._wait_for_connection(timeout_seconds=float(self.config.get("connect_timeout_seconds", 5.0)))
        self._opened = True

    def close(self) -> None:
        connection = self._connection
        client = self._client
        if connection is not None and hasattr(connection, "disconnect"):
            try:
                connection.disconnect()
            except Exception:
                pass
        if client is not None and hasattr(client, "stop"):
            try:
                client.stop()
            except Exception:
                pass
        self._opened = False

    def test(self, *, timeout_seconds: float = 5.0) -> Dict[str, Any]:
        self._ensure_open()
        if hasattr(self._connection, "test"):
            accepted = bool(self._connection.test())
            if not accepted:
                raise ReadError("IEC 104 test frame was not accepted by the remote endpoint")
        connected = bool(getattr(self._connection, "is_connected", False))
        return {
            "status": "ok" if connected else "unknown",
            "connected": connected,
            "active": bool(getattr(self._client, "has_active_connections", False)),
            "open": bool(getattr(self._client, "has_open_connections", False)),
            "timeout_seconds": timeout_seconds,
        }

    def interrogation(self, *, counter: bool = False, timeout_seconds: float = 5.0) -> Dict[str, Any]:
        self._ensure_open()
        method_name = "counter_interrogation" if counter else "interrogation"
        method = getattr(self._connection, method_name, None)
        if not callable(method):
            raise ConfigError(f"IEC 104 runtime does not expose {method_name}()")
        accepted = bool(method(common_address=int(self.config["common_address"]), wait_for_response=True))
        if not accepted:
            raise ReadError(f"IEC 104 {method_name} was not accepted")
        return {"status": "ok", "mode": method_name, "timeout_seconds": timeout_seconds}

    def read_points(self, requests: List[Dict[str, Any]], *, timeout_seconds: float = 5.0) -> List[Dict[str, Any]]:
        self._ensure_open()
        payloads: List[Dict[str, Any]] = []
        for request in requests:
            point = self._get_or_create_point(request)
            before_processed = self._to_epoch(getattr(getattr(point, "info", None), "processed_at", None))
            accepted = bool(point.read())
            if not accepted:
                raise ReadError(f"IEC 104 read command not accepted for IOA {request['io_address']}")
            self._wait_for_point_update(point, before_processed=before_processed, timeout_seconds=timeout_seconds)
            payloads.append(self._payload_from_point(point, request))
        return payloads

    def _get_or_create_point(self, request: Dict[str, Any]):
        key = (int(request["io_address"]), str(request["asdu_type"]))
        existing = self._points.get(key)
        if existing is not None:
            return existing
        point = self._station.add_point(io_address=key[0], type=self._resolve_type(key[1]), report_ms=int(request.get("report_ms", 0)))
        if point is None:
            raise ReadError(f"Unable to register IEC 104 point for IOA {key[0]} type {key[1]}")
        self._points[key] = point
        return point

    def _resolve_type(self, asdu_type: str):
        value = getattr(self._c104.Type, asdu_type, None)
        if value is None:
            raise ConfigError(f"c104 runtime does not expose Type.{asdu_type}")
        return value

    def _wait_for_connection(self, *, timeout_seconds: float) -> None:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            if bool(getattr(self._connection, "is_connected", False)):
                return
            time.sleep(0.05)
        raise TransientConnectionError(
            "Timed out waiting for IEC 104 connection to open",
            details={"timeout_seconds": timeout_seconds, "host": self.config.get("host"), "port": self.config.get("port")},
        )

    def _wait_for_point_update(self, point: Any, *, before_processed: Optional[float], timeout_seconds: float) -> None:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            info = getattr(point, "info", None)
            processed = self._to_epoch(getattr(info, "processed_at", None))
            value = getattr(info, "value", getattr(point, "value", None))
            if processed is not None and (before_processed is None or processed > before_processed):
                return
            if value is not None:
                return
            time.sleep(0.05)

    def _payload_from_point(self, point: Any, request: Dict[str, Any]) -> Dict[str, Any]:
        info = getattr(point, "info", None)
        value = getattr(info, "value", getattr(point, "value", None))
        quality = self._normalize_quality(getattr(info, "quality", getattr(point, "quality", None)))
        recorded_at = getattr(info, "recorded_at", None)
        processed_at = getattr(info, "processed_at", None)
        return {
            "status": "ok",
            "io_address": int(getattr(point, "io_address", request["io_address"])),
            "asdu_type": self._normalize_type(getattr(point, "type", request["asdu_type"])),
            "value": self._normalize_value(value),
            "raw": self._normalize_value(value),
            "quality": quality,
            "source_timestamp": self._normalize_timestamp(recorded_at) or self._normalize_timestamp(processed_at),
            "processed_timestamp": self._normalize_timestamp(processed_at),
        }

    def _ensure_open(self) -> None:
        if not self._opened or self._client is None or self._connection is None or self._station is None:
            raise ConfigError("IEC 104 client is not connected")

    def _normalize_type(self, value: Any) -> str:
        if value is None:
            return "unknown"
        return str(getattr(value, "name", value))

    def _normalize_quality(self, value: Any) -> Any:
        if value is None:
            return "unknown"
        if hasattr(value, "name"):
            return str(value.name)
        if isinstance(value, (str, int, float, bool)):
            return value
        try:
            return str(value)
        except Exception:
            return "unknown"

    def _normalize_timestamp(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.astimezone().strftime("%Y-%m-%dT%H:%M:%S.%f%z")
        return str(value)

    def _to_epoch(self, value: Any) -> Optional[float]:
        if value is None:
            return None
        if isinstance(value, datetime):
            try:
                return value.timestamp()
            except Exception:
                return None
        return None

    def _normalize_value(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, (list, tuple)):
            return [self._normalize_value(item) for item in value]
        if isinstance(value, dict):
            return {str(k): self._normalize_value(v) for k, v in value.items()}
        if hasattr(value, "name"):
            return str(value.name)
        return str(value)


class IEC104Connector(BaseConnector):
    connector_id = "iec104"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 10
    max_retries = 2

    DEFAULT_TCP_PORT = 2404
    client_factory = IEC104LiveClient

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        self.disconnect()
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = int(math.ceil(normalized["timeout_seconds"]))
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])
            self.config = normalized

            source = self.source(
                host=normalized["host"],
                source_type="rtu",
                vendor=str(normalized.get("vendor") or "generic"),
                extra={
                    "protocol": "iec104",
                    "port": normalized.get("port"),
                    "common_address": normalized["common_address"],
                    "originator_address": normalized["originator_address"],
                },
            )

            if normalized.get("dry_run"):
                self.client = {"mode": "dry_run", "config": normalized}
                self.connected = True
                log_event("info", "iec104.connect.dry_run", connector=self.connector_id, source=source)
                return True

            client = self._build_client(normalized)
            (_result, meta) = self.with_retry(lambda: (client.open() or True))
            self.client = client
            self.connected = True
            if normalized.get("interrogation_on_connect"):
                self._interrogation(client, counter=False)
            if normalized.get("counter_interrogation_on_connect"):
                self._interrogation(client, counter=True)
            log_event(
                "info",
                "iec104.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "iec104.connect.failed",
                connector=self.connector_id,
                error=self._error_payload(exc),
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
        source = self._last_source or self.source(source_type="rtu", vendor="generic", extra={"protocol": "iec104"})
        try:
            effective = self._apply_profile(query)
            requests = self._normalize_read_requests(effective)
            domain = str(effective.get("domain") or requests[0].get("domain") or "raw") if requests else "raw"

            if effective.get("dry_run"):
                records = [self._dry_run_record(item, index=index + 1) for index, item in enumerate(requests)]
                return self.ok(
                    source,
                    domain,
                    records,
                    {
                        "mode": "dry_run",
                        "request_count": len(requests),
                        "record_count": len(records),
                        "profile": effective.get("profile"),
                        "common_address": self.config.get("common_address"),
                        "session": self._session_summary(),
                        "addressing": self._query_trace(requests),
                        "preflight_summary": self._preflight_summary(),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            if effective.get("interrogation"):
                self._interrogation(self.client, counter=False)
            if effective.get("counter_interrogation"):
                self._interrogation(self.client, counter=True)
            payloads = self._read_with_reconnect(requests)
            records: List[Dict[str, Any]] = []
            issues: List[Dict[str, Any]] = []
            for request, payload in zip(requests, payloads):
                try:
                    records.append(self._record_from_result(request, payload))
                except Exception as exc:
                    issues.append({"request": self._public_request(request), "error": self._error_payload(exc)})

            metadata = {
                "request_count": len(requests),
                "record_count": len(records),
                "successful_reads": len(records),
                "failed_reads": len(issues),
                "profile": effective.get("profile"),
                "common_address": self.config.get("common_address"),
                "originator_address": self.config.get("originator_address"),
                "session": self._session_summary(),
                "addressing": self._query_trace(requests),
                "preflight_summary": self._preflight_summary(),
            }
            elapsed = time.time() - start
            if records and issues:
                return self.partial(
                    source,
                    domain,
                    records,
                    metadata,
                    elapsed,
                    error={"code": "partial_read", "message": "Some IEC 104 point reads failed", "details": {"issues": issues}},
                )
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
            return self.ok(source, domain, records, metadata, elapsed)
        except Exception as exc:
            error = self._error_payload(exc)
            log_event(
                "error",
                "iec104.read.failed",
                connector=self.connector_id,
                source=source,
                error=error,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="rtu", vendor="generic", extra={"protocol": "iec104"})
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "target": self.config.get("host"),
                        "port": self.config.get("port"),
                        "common_address": self.config.get("common_address"),
                    }],
                    {"mode": "dry_run", "profiles": sorted(self.config.get("profiles", {}).keys()), "session": self._session_summary(), "preflight_summary": self._preflight_summary()},
                    time.time() - start,
                )
            self._ensure_connected()
            health = self._test_connection(self.client)
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "target": self.config.get("host"),
                    "port": self.config.get("port"),
                    "common_address": self.config.get("common_address"),
                    "health": health.get("status", "ok"),
                }],
                {"protocol": "iec104", "health": health, "session": self._session_summary(), "preflight_summary": self._preflight_summary()},
                time.time() - start,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="rtu", vendor="generic", extra={"protocol": "iec104"})
        items: List[dict] = [{
            "type": "notes",
            "source": source,
            "transport": "IEC 60870-5-104 client",
            "relation": [
                "IEC 104 does not provide a universal self-describing browse tree for unknown telemetry points.",
                "Practical reads depend on a known station/common address, known IOA values and known ASDU types.",
                "This connector therefore supports honest capability discovery, configured profiles and documented ASDU coverage instead of pretending to auto-discover unknown RTUs.",
                "Covered scope is client-side connect/test/read for known points; control commands, TLS/security deployment and field validation are out of scope here.",
            ],
        }]
        if self.config:
            items.append({
                "type": "configuration",
                "source": source,
                "host": self.config.get("host"),
                "port": self.config.get("port"),
                "common_address": self.config.get("common_address"),
                "originator_address": self.config.get("originator_address"),
                "init_mode": self.config.get("init_mode"),
                "interrogation_on_connect": self.config.get("interrogation_on_connect"),
                "counter_interrogation_on_connect": self.config.get("counter_interrogation_on_connect"),
            })
        items.append({
            "type": "supported_asdu_types",
            "items": [{"asdu_type": asdu_type} for asdu_type in sorted(SUPPORTED_TYPES)],
        })
        items.append({
            "type": "profiles",
            "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
            "note": "Profiles are the realistic way to package known station/IOA/type maps for repeatable IEC 104 reads.",
        })
        items.append({
            "type": "session_semantics",
            "source": source,
            "transport": "tcp",
            "addressing": {
                "common_address": self.config.get("common_address") if self.config else 1,
                "originator_address": self.config.get("originator_address") if self.config else 0,
                "point_identity": ["common_address", "io_address", "asdu_type"],
            },
            "read_semantics": [
                "Known station/common address plus IOA and ASDU type are required for deterministic reads.",
                "Interrogation options act as bounded freshness helpers, not generic auto-discovery of unknown stations.",
                "Dry-run validates ASDU/address semantics but does not prove RTU interoperability or timing behavior.",
            ],
        })
        items.append({
            "type": "preflight_summary",
            "source": source,
            **self._preflight_summary(),
        })
        items.append({
            "type": "limitations",
            "automatic_unknown_ioa_discovery": False,
            "write_commands": False,
            "tls_runtime_configured_here": False,
        })
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run_preview",
                "items": [
                    self._dry_run_record({"asdu_type": "M_SP_NA_1", "io_address": 11, "name": "breaker_closed", "domain": "raw"}, index=1),
                    self._dry_run_record({"asdu_type": "M_ME_NC_1", "io_address": 12, "name": "line_voltage", "domain": "energy", "engineering_unit": "V"}, index=2),
                ],
            })
        return items


    def _session_summary(self) -> Dict[str, Any]:
        return {
            "target": self.config.get("host"),
            "port": self.config.get("port"),
            "common_address": self.config.get("common_address"),
            "originator_address": self.config.get("originator_address"),
            "init_mode": self.config.get("init_mode"),
            "interrogation_on_connect": bool(self.config.get("interrogation_on_connect", False)),
            "counter_interrogation_on_connect": bool(self.config.get("counter_interrogation_on_connect", False)),
            "connected": bool(self.connected),
            "dry_run": bool(self.config.get("dry_run", False)),
        }

    def _preflight_summary(self) -> Dict[str, Any]:
        return {
            "mode": "config_only" if not self.connected or self.config.get("dry_run") else "runtime_open",
            "dependency_runtime": "c104/lib60870 runtime required for live sessions",
            "dependency_available": hasattr(self.client, "read_points") if self.client and not isinstance(self.client, dict) else bool(self.config.get("dry_run")),
            "addressing_ready": bool(self.config.get("common_address") is not None),
            "known_profiles": sorted(self.config.get("profiles", {}).keys()),
        }

    def _query_trace(self, requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "request_count": len(requests),
            "io_addresses": [int(item["io_address"]) for item in requests],
            "asdu_types": sorted({str(item["asdu_type"]) for item in requests}),
            "report_ms_values": sorted({int(item.get("report_ms", 0)) for item in requests}),
            "named_points": [item["name"] for item in requests],
        }

    def _build_client(self, config: Dict[str, Any]):
        factory = self.client_factory or IEC104LiveClient
        return factory(config)

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)

        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["vendor"] = str(normalized.get("vendor") or "generic")
        normalized["host"] = self._required_string(normalized.get("host"), field="host")
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_TCP_PORT), field="port", minimum=1, maximum=65535)
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["test_timeout_seconds"] = self._coerce_float(normalized.get("test_timeout_seconds", normalized["timeout_seconds"]), field="test_timeout_seconds", minimum=0.1)
        normalized["tick_rate_ms"] = self._coerce_int(normalized.get("tick_rate_ms", 100), field="tick_rate_ms", minimum=50, maximum=60000)
        normalized["command_timeout_ms"] = self._coerce_int(normalized.get("command_timeout_ms", 5000), field="command_timeout_ms", minimum=100, maximum=600000)
        normalized["common_address"] = self._coerce_int(normalized.get("common_address", 1), field="common_address", minimum=1, maximum=65534)
        normalized["originator_address"] = self._coerce_int(normalized.get("originator_address", 0), field="originator_address", minimum=0, maximum=255)
        normalized["init_mode"] = self._normalize_init_mode(normalized.get("init_mode", "interrogation"))
        normalized["interrogation_on_connect"] = self._coerce_bool(normalized.get("interrogation_on_connect", False), field="interrogation_on_connect")
        normalized["counter_interrogation_on_connect"] = self._coerce_bool(normalized.get("counter_interrogation_on_connect", False), field="counter_interrogation_on_connect")
        normalized["read_max_points"] = self._coerce_int(normalized.get("read_max_points", 100), field="read_max_points", minimum=1, maximum=1000)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 3.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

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

    def _normalize_read_requests(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_requests = query.get("requests")
        if raw_requests is None and query.get("points") is not None:
            raw_requests = query.get("points")
        if raw_requests is None:
            if query.get("dry_run") and not any(query.get(key) not in (None, "") for key in ("io_address", "ioa", "asdu_type", "type", "point_type")):
                raw_requests = [{"io_address": 11, "asdu_type": "M_ME_NC_1", "name": "simulated_measurement"}]
            else:
                raw_requests = [query]
        if isinstance(raw_requests, str):
            try:
                raw_requests = json.loads(raw_requests)
            except json.JSONDecodeError as exc:
                raise ConfigError("requests/points must be a list or JSON array string") from exc
        if not isinstance(raw_requests, list):
            raise ConfigError("requests/points must be a list")

        requests = [self._normalize_point_request(item if isinstance(item, dict) else {"io_address": item}, query_defaults=query) for item in raw_requests]
        if not requests:
            raise ConfigError("At least one IEC 104 point request is required")
        max_points = int(self.config.get("read_max_points", 100)) if self.config else 100
        if len(requests) > max_points:
            raise ConfigError(f"Requested {len(requests)} points but read_max_points is {max_points}")
        return requests

    def _normalize_point_request(self, payload: Dict[str, Any], *, query_defaults: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        query_defaults = dict(query_defaults or {})
        item = {**query_defaults, **dict(payload or {})}
        for transient_key in ("profile", "requests", "points"):
            item.pop(transient_key, None)

        if item.get("io_address") in (None, "") and item.get("ioa") not in (None, ""):
            item["io_address"] = item.get("ioa")
        if item.get("io_address") in (None, ""):
            raise ConfigError("io_address is required for each IEC 104 point request")
        io_address = self._coerce_int(item.get("io_address"), field="io_address", minimum=0, maximum=16777215)
        asdu_type = self._normalize_asdu_type(item.get("asdu_type") or item.get("type") or item.get("point_type"))
        domain = self._normalize_domain(item.get("domain", "raw"))
        scale = self._coerce_float(item.get("scale", 1.0), field="scale")
        offset = self._coerce_float(item.get("offset", 0.0), field="offset")
        engineering_unit = self._optional_string(item.get("engineering_unit") or item.get("unit") or item.get("measurement_unit"))
        name = self._optional_string(item.get("name")) or f"{asdu_type.lower()}_{io_address}"
        report_ms = self._coerce_int(item.get("report_ms", 0), field="report_ms", minimum=0, maximum=86400000)
        return {
            "io_address": io_address,
            "asdu_type": asdu_type,
            "name": name,
            "domain": domain,
            "scale": scale,
            "offset": offset,
            "engineering_unit": engineering_unit,
            "report_ms": report_ms,
        }

    def _read_with_reconnect(self, requests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        def _do_read():
            return self.client.read_points(requests, timeout_seconds=float(self.config.get("read_timeout_seconds", self.timeout_seconds)))

        try:
            payloads, _meta = self.with_retry(_do_read)
            return self._validate_live_payloads(requests, payloads)
        except Exception as exc:
            if not is_transient_exception(exc):
                raise
            self._reconnect()
            payloads, _meta = self.with_retry(_do_read)
            return self._validate_live_payloads(requests, payloads)

    def _validate_live_payloads(self, requests: List[Dict[str, Any]], payloads: Any) -> List[Dict[str, Any]]:
        if not isinstance(payloads, list):
            raise ReadError("IEC 104 client must return a list of point payloads")
        if len(payloads) != len(requests):
            raise ReadError(f"IEC 104 client returned {len(payloads)} results for {len(requests)} requests")
        normalized: List[Dict[str, Any]] = []
        for payload in payloads:
            if not isinstance(payload, dict):
                raise ReadError("Each IEC 104 point payload must be an object")
            normalized.append(payload)
        return normalized

    def _record_from_result(self, request: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
        quality = payload.get("quality", "good")
        status = str(payload.get("status") or "ok")
        if status not in {"ok", "good", "success"}:
            raise ReadError(str(payload.get("message") or f"Point read failed for {request['name']}"), details={"payload": self._sanitize_for_log(payload)})

        raw_value = payload.get("raw", payload.get("value"))
        decoded = self._apply_scale_offset(payload.get("value"), request["scale"], request["offset"])
        record = {
            "name": request["name"],
            "io_address": int(payload.get("io_address", request["io_address"])),
            "asdu_type": str(payload.get("asdu_type") or request["asdu_type"]),
            "value": decoded,
            "raw": self._normalize_value(raw_value),
            "decoded": self._normalize_value(decoded),
            "quality": self._normalize_value(quality),
            "source_timestamp": payload.get("source_timestamp") or self.now_iso(),
        }
        if payload.get("processed_timestamp") not in (None, ""):
            record["processed_timestamp"] = payload.get("processed_timestamp")
        if request.get("engineering_unit"):
            record["engineering_unit"] = request["engineering_unit"]
        return record

    def _test_connection(self, client: Any) -> Dict[str, Any]:
        if not hasattr(client, "test"):
            return {"status": "unknown", "message": "client does not expose test"}
        result, meta = self.with_retry(lambda: client.test(timeout_seconds=float(self.config.get("test_timeout_seconds", self.timeout_seconds))))
        if isinstance(result, dict):
            result = dict(result)
        else:
            result = {"status": "ok", "result": self._normalize_value(result)}
        result.setdefault("status", "ok")
        result["attempts"] = meta["attempts"]
        result["elapsed_seconds"] = meta["elapsed_seconds"]
        return result

    def _interrogation(self, client: Any, *, counter: bool) -> Dict[str, Any]:
        if not hasattr(client, "interrogation"):
            return {"status": "unknown", "message": "client does not expose interrogation"}
        result, meta = self.with_retry(
            lambda: client.interrogation(counter=counter, timeout_seconds=float(self.config.get("test_timeout_seconds", self.timeout_seconds)))
        )
        if isinstance(result, dict):
            result = dict(result)
        else:
            result = {"status": "ok", "result": self._normalize_value(result)}
        result.setdefault("status", "ok")
        result["attempts"] = meta["attempts"]
        result["elapsed_seconds"] = meta["elapsed_seconds"]
        return result

    def _reconnect(self) -> None:
        if not self.config:
            raise ConfigError("No saved configuration to reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        log_event("warning", "iec104.reconnect.attempt", connector=self.connector_id, source=self._last_source)
        self.disconnect()
        if not self.connect(reconnect_config):
            raise TransientConnectionError("Reconnection to IEC 104 endpoint failed", details={"source": self._last_source})

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be a mapping or JSON object string") from exc
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        profiles: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - ALLOWED_PROFILE_KEYS)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            profiles[str(name)] = dict(profile)
        return profiles

    def _normalize_asdu_type(self, value: Any) -> str:
        if value in (None, ""):
            raise ConfigError("Provide asdu_type/type for each IEC 104 point request")
        alias = str(value).strip()
        normalized = TYPE_ALIASES.get(alias)
        if normalized is None:
            normalized = TYPE_ALIASES.get(alias.lower().replace("-", "_").replace(" ", "_"))
        if normalized is None or normalized not in SUPPORTED_TYPES:
            raise ConfigError(f"Unsupported IEC 104 asdu_type: {value}")
        return normalized

    def _normalize_init_mode(self, value: Any) -> str:
        raw = str(value or "interrogation").strip().lower().replace("-", "_").replace(" ", "_")
        normalized = INIT_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("init_mode must be one of: all, interrogation, counter_interrogation, none")
        return normalized

    def _normalize_domain(self, value: Any) -> str:
        text = str(value or "raw").strip().lower()
        if text not in DOMAIN_VALUES:
            raise ConfigError("domain must be one of: raw, production, maintenance, energy, quality")
        return text

    def _apply_scale_offset(self, value: Any, scale: float, offset: float) -> Any:
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, (int, float)):
            return (float(value) * scale) + offset
        return value

    def _dry_run_record(self, request: Dict[str, Any], *, index: int) -> Dict[str, Any]:
        asdu_type = request["asdu_type"]
        value: Any
        if asdu_type in {"M_SP_NA_1", "M_SP_TB_1"}:
            value = bool(index % 2)
        elif asdu_type in {"M_DP_NA_1", "M_DP_TB_1"}:
            value = "ON" if index % 2 else "OFF"
        elif asdu_type in {"M_ST_NA_1", "M_ST_TB_1"}:
            value = index
        elif asdu_type in {"M_BO_NA_1", "M_BO_TB_1"}:
            value = {"bit0": bool(index % 2), "bit1": True}
        elif asdu_type in {"M_ME_NA_1", "M_ME_NB_1", "M_ME_NC_1", "M_ME_TD_1", "M_ME_TE_1", "M_ME_TF_1"}:
            value = round(index * 12.5, 3)
        elif asdu_type in {"M_IT_NA_1", "M_IT_TB_1"}:
            value = index * 100
        else:
            value = index
        decoded = self._apply_scale_offset(value, request.get("scale", 1.0), request.get("offset", 0.0))
        record = {
            "name": request["name"],
            "io_address": request["io_address"],
            "asdu_type": asdu_type,
            "value": decoded,
            "raw": value,
            "decoded": decoded,
            "quality": "simulated",
            "source_timestamp": self.now_iso(),
        }
        if request.get("engineering_unit"):
            record["engineering_unit"] = request["engineering_unit"]
        return record

    def _public_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "name": request.get("name"),
            "io_address": request.get("io_address"),
            "asdu_type": request.get("asdu_type"),
        }

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, ConfigError):
            code = "not_connected" if str(exc) == "Connector is not connected" else exc.code
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ReadError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, DiscoverError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, PermanentConnectionError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, TransientConnectionError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "connector_error", "message": str(exc) or exc.__class__.__name__, "details": {"exception_type": exc.__class__.__name__}}

    def _sanitize_for_log(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {str(k): self._sanitize_for_log(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        return value

    def _normalize_value(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, list):
            return [self._normalize_value(item) for item in value]
        if isinstance(value, tuple):
            return [self._normalize_value(item) for item in value]
        if isinstance(value, dict):
            return {str(k): self._normalize_value(v) for k, v in value.items()}
        return str(value)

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

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return out

    def _required_string(self, value: Any, *, field: str) -> str:
        text = self._optional_string(value)
        if not text:
            raise ConfigError(f"{field} is required")
        return text

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

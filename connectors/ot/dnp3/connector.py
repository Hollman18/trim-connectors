from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception


POINT_TYPE_ALIASES = {
    "binary_input": (1, "binary_input"),
    "binary": (1, "binary_input"),
    "bi": (1, "binary_input"),
    "double_bit_binary_input": (3, "double_bit_binary_input"),
    "double_bit": (3, "double_bit_binary_input"),
    "binary_output_status": (10, "binary_output_status"),
    "bos": (10, "binary_output_status"),
    "counter": (20, "counter"),
    "frozen_counter": (21, "frozen_counter"),
    "analog_input": (30, "analog_input"),
    "analog": (30, "analog_input"),
    "ai": (30, "analog_input"),
    "analog_output_status": (40, "analog_output_status"),
    "aos": (40, "analog_output_status"),
    "octet_string": (110, "octet_string"),
    "octets": (110, "octet_string"),
}

TRANSPORT_ALIASES = {
    "tcp": "tcp",
    "tcp_client": "tcp",
    "tcp-client": "tcp",
    "network": "tcp",
    "serial": "serial",
    "rtu": "serial",
}

PARITY_ALIASES = {
    "n": "N",
    "none": "N",
    "e": "E",
    "even": "E",
    "o": "O",
    "odd": "O",
}

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}
ALLOWED_PROFILE_KEYS = {
    "transport",
    "host",
    "port",
    "serial_port",
    "baudrate",
    "data_bits",
    "stop_bits",
    "parity",
    "index",
    "group",
    "variation",
    "point_type",
    "name",
    "requests",
    "points",
    "domain",
    "dry_run",
    "scale",
    "offset",
    "engineering_unit",
    "class",
}


class DNP3LiveClient:
    """Thin DNP3 master adapter boundary.

    This connector intentionally keeps the repo-facing logic in pure Python and isolates the
    live runtime behind a small adapter interface so unit tests remain local and deterministic.

    Realistic target covered by this connector:
    - DNP3 master-side polling over TCP or serial
    - reading already-known points by object group/index (or point_type/index)
    - optional integrity-style health check on connect/test

    Explicitly not claimed here:
    - automatic discovery of unknown point maps
    - control/write/operate commands
    - secure authentication setup
    - unsolicited/event subscription management
    - full opendnp3 stack orchestration in this repo without a validated runtime binding
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self._opened = False
        self._binding_name: Optional[str] = None

    def open(self) -> None:
        try:
            import pydnp3  # type: ignore  # noqa: F401
            self._binding_name = "pydnp3"
        except Exception as exc:
            raise ConfigError(
                "Live DNP3 connectivity requires opendnp3 Python bindings (commonly pydnp3) in the runtime environment. "
                "Local connector logic is implemented, but real master sessions still depend on installing and validating those bindings."
            ) from exc
        self._opened = True

    def close(self) -> None:
        self._opened = False

    def integrity_poll(self, *, timeout_seconds: float = 5.0) -> Dict[str, Any]:
        raise ConfigError(
            "Live DNP3 integrity poll is dependency-gated in this environment. Install validated opendnp3/pydnp3 bindings and test against a real outstation."
        )

    def read_points(self, requests: List[Dict[str, Any]], *, timeout_seconds: float = 5.0) -> List[Dict[str, Any]]:
        raise ConfigError(
            "Live DNP3 point reads are dependency-gated in this environment. Install validated opendnp3/pydnp3 bindings and test against a real outstation."
        )


class DNP3Connector(BaseConnector):
    connector_id = "dnp3"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 10
    max_retries = 2

    DEFAULT_TCP_PORT = 20000
    DEFAULT_BAUDRATE = 9600
    DEFAULT_DATA_BITS = 8
    DEFAULT_STOP_BITS = 1
    DEFAULT_PARITY = "N"

    client_factory = DNP3LiveClient

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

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

            source = self.source(
                host=normalized["host"] if normalized["transport"] == "tcp" else normalized["serial_port"],
                source_type="outstation",
                vendor=str(normalized.get("vendor") or "generic"),
                extra={
                    "protocol": "dnp3",
                    "transport": normalized["transport"],
                    "port": normalized.get("port"),
                    "master_address": normalized["master_address"],
                    "outstation_address": normalized["outstation_address"],
                },
            )

            if normalized.get("dry_run"):
                self.client = {"mode": "dry_run", "config": normalized}
                self.connected = True
                log_event("info", "dnp3.connect.dry_run", connector=self.connector_id, source=source)
                return True

            client = self._build_client(normalized)
            (_result, meta) = self.with_retry(lambda: (client.open() or True))
            self.client = client
            self.connected = True
            if normalized.get("integrity_poll_on_connect"):
                self._integrity_poll(client)
            log_event(
                "info",
                "dnp3.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "dnp3.connect.failed",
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
        source = self._last_source or self.source(source_type="outstation", vendor="generic", extra={"protocol": "dnp3"})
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
                        "transport": self.config.get("transport"),
                        "request_count": len(requests),
                        "record_count": len(records),
                        "profile": effective.get("profile"),
                        "session": self._session_summary(),
                        "addressing": self._query_trace(requests),
                        "preflight_summary": self._preflight_summary(),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            payloads = self._read_with_reconnect(requests)
            records: List[Dict[str, Any]] = []
            issues: List[Dict[str, Any]] = []
            for request, payload in zip(requests, payloads):
                try:
                    records.append(self._record_from_result(request, payload))
                except Exception as exc:
                    issues.append({"request": self._public_request(request), "error": self._error_payload(exc)})

            metadata = {
                "transport": self.config.get("transport"),
                "request_count": len(requests),
                "record_count": len(records),
                "successful_reads": len(records),
                "failed_reads": len(issues),
                "profile": effective.get("profile"),
                "master_address": self.config.get("master_address"),
                "outstation_address": self.config.get("outstation_address"),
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
                    error={"code": "partial_read", "message": "Some DNP3 point reads failed", "details": {"issues": issues}},
                )
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
            return self.ok(source, domain, records, metadata, elapsed)
        except Exception as exc:
            error = self._error_payload(exc)
            log_event(
                "error",
                "dnp3.read.failed",
                connector=self.connector_id,
                source=source,
                error=error,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="outstation", vendor="generic", extra={"protocol": "dnp3"})
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "transport": self.config.get("transport"),
                        "target": self.config.get("host") or self.config.get("serial_port"),
                        "master_address": self.config.get("master_address"),
                        "outstation_address": self.config.get("outstation_address"),
                    }],
                    {
                        "mode": "dry_run",
                        "profiles": sorted(self.config.get("profiles", {}).keys()),
                        "session": self._session_summary(),
                        "preflight_summary": self._preflight_summary(),
                    },
                    time.time() - start,
                )
            self._ensure_connected()
            health = self._integrity_poll(self.client)
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "transport": self.config.get("transport"),
                    "target": self.config.get("host") or self.config.get("serial_port"),
                    "master_address": self.config.get("master_address"),
                    "outstation_address": self.config.get("outstation_address"),
                    "health": health.get("status", "ok"),
                }],
                {"protocol": "dnp3", "health": health, "session": self._session_summary(), "preflight_summary": self._preflight_summary()},
                time.time() - start,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="outstation", vendor="generic", extra={"protocol": "dnp3"})
        items: List[dict] = [{
            "type": "notes",
            "source": source,
            "transport": "DNP3 master",
            "relation": [
                "DNP3 does not expose a standard self-describing point browse model comparable to OPC UA.",
                "Practical reads depend on a known outstation point map: object group / variation / index, or an agreed application tag list.",
                "This connector therefore supports honest capability discovery and profile visibility, not magic discovery of unknown point indexes.",
                "Covered intent is master-side reads over TCP or serial; writes, secure authentication and unsolicited/event orchestration are out of scope here.",
            ],
        }]
        if self.config:
            items.append({
                "type": "configuration",
                "source": source,
                "transport": self.config.get("transport"),
                "host": self.config.get("host"),
                "port": self.config.get("port"),
                "serial_port": self.config.get("serial_port"),
                "master_address": self.config.get("master_address"),
                "outstation_address": self.config.get("outstation_address"),
                "integrity_poll_on_connect": self.config.get("integrity_poll_on_connect"),
            })
        items.append({
            "type": "supported_point_types",
            "items": [
                {"point_type": canonical, "group": group}
                for group, canonical in sorted({value for value in POINT_TYPE_ALIASES.values()}, key=lambda item: item[0])
            ],
        })
        items.append({
            "type": "profiles",
            "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
            "note": "Profiles are the realistic way to package known point maps for repeatable reads.",
        })
        items.append({
            "type": "session_semantics",
            "source": source,
            "transport": self.config.get("transport") if self.config else "tcp",
            "addressing": {
                "master_address": self.config.get("master_address") if self.config else 1,
                "outstation_address": self.config.get("outstation_address") if self.config else 1024,
                "point_identity": ["group/index", "point_type/index", "variation optional", "class optional"],
            },
            "read_semantics": [
                "Reads expect a known outstation map; query metadata echoes group/index/type/class for traceability.",
                "Variation is treated as a caller hint and returned back in records when supplied by request or runtime.",
                "Dry-run validates request shape and addressing semantics but does not prove outstation interoperability.",
            ],
        })
        items.append({
            "type": "preflight_summary",
            "source": source,
            **self._preflight_summary(),
        })
        items.append({
            "type": "limitations",
            "automatic_unknown_point_discovery": False,
            "controls_or_writes": False,
            "secure_authentication_modeled_here": False,
            "runtime_dependency": "pydnp3/opendnp3 bindings plus real outstation validation still required for live sessions",
        })
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run_preview",
                "items": [
                    self._dry_run_record({"point_type": "binary_input", "group": 1, "variation": 2, "index": 0, "name": "breaker_closed", "domain": "raw"}, index=1),
                    self._dry_run_record({"point_type": "analog_input", "group": 30, "variation": 1, "index": 1, "name": "line_voltage", "domain": "energy"}, index=2),
                ],
            })
        return items


    def _session_summary(self) -> Dict[str, Any]:
        return {
            "transport": self.config.get("transport"),
            "target": self.config.get("host") or self.config.get("serial_port"),
            "port": self.config.get("port"),
            "master_address": self.config.get("master_address"),
            "outstation_address": self.config.get("outstation_address"),
            "integrity_poll_on_connect": bool(self.config.get("integrity_poll_on_connect", False)),
            "connected": bool(self.connected),
            "dry_run": bool(self.config.get("dry_run", False)),
        }

    def _preflight_summary(self) -> Dict[str, Any]:
        return {
            "mode": "config_only" if not self.connected or self.config.get("dry_run") else "runtime_open",
            "dependency_runtime": "pydnp3/opendnp3 bindings required for live sessions",
            "dependency_available": hasattr(self.client, "read_points") if self.client and not isinstance(self.client, dict) else bool(self.config.get("dry_run")),
            "addressing_ready": bool(self.config.get("master_address") is not None and self.config.get("outstation_address") is not None),
            "known_profiles": sorted(self.config.get("profiles", {}).keys()),
        }

    def _query_trace(self, requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        groups = sorted({int(item["group"]) for item in requests})
        types = sorted({str(item["point_type"]) for item in requests})
        variations = sorted({int(item["variation"]) for item in requests if item.get("variation") is not None})
        classes = sorted({int(item["class"]) for item in requests if item.get("class") is not None})
        return {
            "request_count": len(requests),
            "indexes": [int(item["index"]) for item in requests],
            "groups": groups,
            "point_types": types,
            "variations": variations,
            "classes": classes,
            "named_points": [item["name"] for item in requests],
        }

    def _build_client(self, config: Dict[str, Any]):
        factory = self.client_factory or DNP3LiveClient
        return factory(config)

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)

        normalized["transport"] = self._normalize_transport(normalized.get("transport", "tcp"))
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["vendor"] = str(normalized.get("vendor") or "generic")
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["test_timeout_seconds"] = self._coerce_float(normalized.get("test_timeout_seconds", normalized["timeout_seconds"]), field="test_timeout_seconds", minimum=0.1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 3.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["master_address"] = self._coerce_int(normalized.get("master_address", 1), field="master_address", minimum=0, maximum=65535)
        normalized["outstation_address"] = self._coerce_int(normalized.get("outstation_address", 1024), field="outstation_address", minimum=0, maximum=65535)
        normalized["integrity_poll_on_connect"] = self._coerce_bool(normalized.get("integrity_poll_on_connect", False), field="integrity_poll_on_connect")
        normalized["read_max_points"] = self._coerce_int(normalized.get("read_max_points", 100), field="read_max_points", minimum=1, maximum=1000)
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))

        if normalized["transport"] == "tcp":
            normalized["host"] = self._required_string(normalized.get("host"), field="host")
            normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_TCP_PORT), field="port", minimum=1, maximum=65535)
            normalized["serial_port"] = None
            normalized["baudrate"] = None
            normalized["data_bits"] = None
            normalized["stop_bits"] = None
            normalized["parity"] = None
        else:
            normalized["host"] = None
            normalized["port"] = None
            normalized["serial_port"] = self._required_string(normalized.get("serial_port") or normalized.get("device"), field="serial_port")
            normalized["baudrate"] = self._coerce_int(normalized.get("baudrate", self.DEFAULT_BAUDRATE), field="baudrate", minimum=1)
            normalized["data_bits"] = self._coerce_int(normalized.get("data_bits", self.DEFAULT_DATA_BITS), field="data_bits", minimum=5, maximum=8)
            normalized["stop_bits"] = self._coerce_int(normalized.get("stop_bits", self.DEFAULT_STOP_BITS), field="stop_bits", minimum=1, maximum=2)
            normalized["parity"] = self._normalize_parity(normalized.get("parity", self.DEFAULT_PARITY))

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
            raw_requests = [query]
        if isinstance(raw_requests, str):
            try:
                raw_requests = json.loads(raw_requests)
            except json.JSONDecodeError as exc:
                raise ConfigError("requests/points must be a list or JSON array string") from exc
        if not isinstance(raw_requests, list):
            raise ConfigError("requests/points must be a list")

        requests = [self._normalize_point_request(item if isinstance(item, dict) else {"index": item}, query_defaults=query) for item in raw_requests]
        if not requests:
            raise ConfigError("At least one DNP3 point request is required")
        max_points = int(self.config.get("read_max_points", 100)) if self.config else 100
        if len(requests) > max_points:
            raise ConfigError(f"Requested {len(requests)} points but read_max_points is {max_points}")
        return requests

    def _normalize_point_request(self, payload: Dict[str, Any], *, query_defaults: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        query_defaults = dict(query_defaults or {})
        item = {**query_defaults, **dict(payload or {})}
        if item.get("profile") is not None:
            item.pop("profile", None)
        if item.get("requests") is not None:
            item.pop("requests", None)
        if item.get("points") is not None:
            item.pop("points", None)

        if item.get("index") in (None, ""):
            raise ConfigError("index is required for each DNP3 point request")
        index = self._coerce_int(item.get("index"), field="index", minimum=0)
        group, point_type = self._normalize_group_and_type(item.get("group"), item.get("point_type") or item.get("type"))
        variation = self._coerce_optional_int(item.get("variation"), field="variation", minimum=0)
        domain = self._normalize_domain(item.get("domain", "raw"))
        klass = self._coerce_optional_int(item.get("class") if item.get("class") is not None else item.get("clazz"), field="class", minimum=0, maximum=3)
        scale = self._coerce_float(item.get("scale", 1.0), field="scale")
        offset = self._coerce_float(item.get("offset", 0.0), field="offset")
        engineering_unit = self._optional_string(item.get("engineering_unit") or item.get("unit") or item.get("measurement_unit"))
        name = self._optional_string(item.get("name")) or f"{point_type}_{index}"
        return {
            "index": index,
            "group": group,
            "variation": variation,
            "point_type": point_type,
            "name": name,
            "domain": domain,
            "class": klass,
            "scale": scale,
            "offset": offset,
            "engineering_unit": engineering_unit,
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
            raise ReadError("DNP3 client must return a list of point payloads")
        if len(payloads) != len(requests):
            raise ReadError(f"DNP3 client returned {len(payloads)} results for {len(requests)} requests")
        normalized: List[Dict[str, Any]] = []
        for payload in payloads:
            if not isinstance(payload, dict):
                raise ReadError("Each DNP3 point payload must be an object")
            normalized.append(payload)
        return normalized

    def _record_from_result(self, request: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
        quality = str(payload.get("quality") or "good")
        status = str(payload.get("status") or "ok")
        if status not in {"ok", "good", "success"}:
            raise ReadError(str(payload.get("message") or f"Point read failed for {request['name']}"), details={"payload": self._sanitize_for_log(payload)})

        raw_value = payload.get("raw", payload.get("value"))
        decoded = self._apply_scale_offset(payload.get("value"), request["scale"], request["offset"])
        record = {
            "name": request["name"],
            "index": request["index"],
            "group": int(payload.get("group", request["group"])),
            "variation": payload.get("variation", request.get("variation")),
            "point_type": str(payload.get("point_type") or request["point_type"]),
            "class": payload.get("class", request.get("class")),
            "value": decoded,
            "raw": self._normalize_value(raw_value),
            "decoded": self._normalize_value(decoded),
            "quality": quality,
            "flags": self._normalize_value(payload.get("flags")),
            "source_timestamp": payload.get("source_timestamp") or self.now_iso(),
        }
        if request.get("engineering_unit"):
            record["engineering_unit"] = request["engineering_unit"]
        if payload.get("description") not in (None, ""):
            record["description"] = str(payload.get("description"))
        return record

    def _integrity_poll(self, client: Any) -> Dict[str, Any]:
        if not hasattr(client, "integrity_poll"):
            return {"status": "unknown", "message": "client does not expose integrity_poll"}
        result, meta = self.with_retry(lambda: client.integrity_poll(timeout_seconds=float(self.config.get("test_timeout_seconds", self.timeout_seconds))))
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
        log_event("warning", "dnp3.reconnect.attempt", connector=self.connector_id, source=self._last_source)
        self.disconnect()
        if not self.connect(reconnect_config):
            raise TransientConnectionError("Reconnection to DNP3 outstation failed", details={"source": self._last_source})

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

    def _normalize_group_and_type(self, group: Any, point_type: Any) -> Tuple[int, str]:
        normalized_type = None
        if point_type not in (None, ""):
            alias = str(point_type).strip().lower().replace("-", "_").replace(" ", "_")
            mapped = POINT_TYPE_ALIASES.get(alias)
            if not mapped:
                raise ConfigError(f"Unsupported point_type: {point_type}")
            normalized_type = mapped[1]
            mapped_group = mapped[0]
            if group in (None, ""):
                return mapped_group, normalized_type
            parsed_group = self._coerce_int(group, field="group", minimum=1)
            if parsed_group != mapped_group:
                raise ConfigError(f"group {parsed_group} does not match point_type {normalized_type} (expected group {mapped_group})")
            return parsed_group, normalized_type
        if group in (None, ""):
            raise ConfigError("Provide point_type or group for each DNP3 point request")
        parsed_group = self._coerce_int(group, field="group", minimum=1)
        for alias_group, alias_type in {value for value in POINT_TYPE_ALIASES.values()}:
            if alias_group == parsed_group:
                normalized_type = alias_type
                break
        return parsed_group, normalized_type or f"group_{parsed_group}"

    def _normalize_transport(self, value: Any) -> str:
        raw = str(value or "tcp").strip().lower()
        normalized = TRANSPORT_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("transport must be one of: tcp, serial")
        return normalized

    def _normalize_parity(self, value: Any) -> str:
        raw = str(value or self.DEFAULT_PARITY).strip().lower()
        normalized = PARITY_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("parity must be one of: N, E, O")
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
        point_type = request["point_type"]
        value: Any
        flags: Any = None
        if point_type in {"binary_input", "binary_output_status", "double_bit_binary_input"}:
            value = bool(index % 2)
            flags = {"online": True, "restart": False}
        elif point_type in {"counter", "frozen_counter"}:
            value = index * 10
            flags = {"online": True, "rollover": False}
        elif point_type in {"analog_input", "analog_output_status"}:
            value = round((index * 12.5), 3)
            flags = {"online": True, "over_range": False}
        elif point_type == "octet_string":
            value = f"SIM-{request['name']}"
            flags = {"online": True}
        else:
            value = index
            flags = {"online": True}
        decoded = self._apply_scale_offset(value, request.get("scale", 1.0), request.get("offset", 0.0))
        record = {
            "name": request["name"],
            "index": request["index"],
            "group": request["group"],
            "variation": request.get("variation"),
            "point_type": point_type,
            "class": request.get("class"),
            "value": decoded,
            "raw": value,
            "decoded": decoded,
            "quality": "simulated",
            "flags": flags,
            "source_timestamp": self.now_iso(),
        }
        if request.get("engineering_unit"):
            record["engineering_unit"] = request["engineering_unit"]
        return record

    def _public_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "name": request.get("name"),
            "index": request.get("index"),
            "group": request.get("group"),
            "variation": request.get("variation"),
            "point_type": request.get("point_type"),
            "class": request.get("class"),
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
        text = self._optional_string(value)
        if not text:
            raise ConfigError(f"{field} is required")
        return text

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

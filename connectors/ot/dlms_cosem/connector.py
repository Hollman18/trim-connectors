from __future__ import annotations

import json
import string
import time
from typing import Any, Dict, List, Optional, Tuple

from core.base_connector import BaseConnector
from core.errors import ConfigError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception

TRANSPORT_ALIASES = {
    "tcp": "tcp",
    "wrapper": "tcp",
    "tcp_wrapper": "tcp",
    "tcp-wrapper": "tcp",
    "serial": "serial",
    "hdlc": "serial",
    "serial_hdlc": "serial",
    "serial-hdlc": "serial",
    "gateway": "gateway",
    "gateway_tcp": "gateway",
    "gateway-tcp": "gateway",
    "hdlc_tcp": "gateway",
    "hdlc-tcp": "gateway",
    "tcp_hdlc": "gateway",
    "tcp-hdlc": "gateway",
}

AUTH_MODE_ALIASES = {
    "none": "none",
    "public": "none",
    "no_auth": "none",
    "no-auth": "none",
    "lls": "lls",
    "low": "lls",
    "low_level": "lls",
    "low-level": "lls",
    "password": "lls",
    "hls_gmac": "hls_gmac",
    "hls-gmac": "hls_gmac",
    "gmac": "hls_gmac",
    "hls_common": "hls_common",
    "hls-common": "hls_common",
    "hls": "hls_common",
    "common": "hls_common",
}

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}

INTERFACE_ALIASES = {
    "data": (1, "DATA"),
    "register": (3, "REGISTER"),
    "extended_register": (4, "EXTENDED_REGISTER"),
    "extended-register": (4, "EXTENDED_REGISTER"),
    "demand_register": (5, "DEMAND_REGISTER"),
    "demand-register": (5, "DEMAND_REGISTER"),
    "profile_generic": (7, "PROFILE_GENERIC"),
    "profile-generic": (7, "PROFILE_GENERIC"),
    "clock": (8, "CLOCK"),
    "association_ln": (15, "ASSOCIATION_LN"),
    "association-ln": (15, "ASSOCIATION_LN"),
    "association_sn": (12, "ASSOCIATION_SN"),
    "association-sn": (12, "ASSOCIATION_SN"),
    "register_monitor": (21, "REGISTER_MONITOR"),
    "register-monitor": (21, "REGISTER_MONITOR"),
    "disconnect_control": (70, "DISCONNECT_CONTROL"),
    "disconnect-control": (70, "DISCONNECT_CONTROL"),
    "security_setup": (64, "SECURITY_SETUP"),
    "security-setup": (64, "SECURITY_SETUP"),
}

ALLOWED_PROFILE_KEYS = {
    "transport",
    "host",
    "port",
    "serial_port",
    "baudrate",
    "timeout_seconds",
    "auth_mode",
    "password",
    "secret",
    "encryption_key_hex",
    "authentication_key_hex",
    "client_system_title_hex",
    "meter_system_title_hex",
    "security_suite",
    "client_logical_address",
    "server_logical_address",
    "client_physical_address",
    "server_physical_address",
    "extended_addressing",
    "use_get_many",
    "request_timeout_seconds",
    "test_point",
    "reads",
    "points",
    "domain",
    "dry_run",
    "name",
    "scaler",
    "scale",
    "offset",
    "engineering_unit",
    "obis",
    "logical_name",
    "interface",
    "class_id",
    "attribute",
}


class DlmsCosemLiveClient:
    """Thin boundary around the dlms-cosem library.

    Purposefully keeps the repo-facing connector logic testable with fake clients.
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self._lib = None
        self._client = None
        self._opened = False

    def open(self) -> None:
        try:
            from dlms_cosem.client import DlmsClient
            from dlms_cosem.io import BlockingTcpIO, HdlcTransport, SerialIO, TcpTransport
            from dlms_cosem.security import (
                HighLevelSecurityCommonAuthentication,
                HighLevelSecurityGmacAuthentication,
                LowLevelSecurityAuthentication,
                NoSecurityAuthentication,
            )
            from dlms_cosem import cosem, enumerations, utils
        except Exception as exc:
            raise ConfigError(
                "Live DLMS/COSEM connectivity requires the Python package 'dlms-cosem' in the runtime environment"
            ) from exc

        self._lib = {
            "DlmsClient": DlmsClient,
            "BlockingTcpIO": BlockingTcpIO,
            "SerialIO": SerialIO,
            "TcpTransport": TcpTransport,
            "HdlcTransport": HdlcTransport,
            "NoSecurityAuthentication": NoSecurityAuthentication,
            "LowLevelSecurityAuthentication": LowLevelSecurityAuthentication,
            "HighLevelSecurityGmacAuthentication": HighLevelSecurityGmacAuthentication,
            "HighLevelSecurityCommonAuthentication": HighLevelSecurityCommonAuthentication,
            "cosem": cosem,
            "enumerations": enumerations,
            "utils": utils,
        }

        auth = self._build_authentication()
        transport = self._build_transport()
        self._client = DlmsClient(
            transport=transport,
            authentication=auth,
            encryption_key=self._optional_bytes(self.config.get("encryption_key_hex")),
            authentication_key=self._optional_bytes(self.config.get("authentication_key_hex")),
            security_suite=int(self.config.get("security_suite", 0)),
            client_system_title=self._optional_bytes(self.config.get("client_system_title_hex")),
            client_initial_invocation_counter=int(self.config.get("client_initial_invocation_counter", 0)),
            meter_initial_invocation_counter=int(self.config.get("meter_initial_invocation_counter", 0)),
            timeout=int(self.config.get("request_timeout_seconds", self.config.get("timeout_seconds", 10))),
        )
        self._client.connect()
        self._client.associate()
        self._opened = True

    def close(self) -> None:
        if not self._client:
            self._opened = False
            return
        try:
            self._client.release_association()
        except Exception:
            pass
        try:
            self._client.disconnect()
        except Exception:
            pass
        self._opened = False

    def ping(self, test_point: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if test_point:
            result = self.read_points([test_point], use_get_many=False)[0]
            return {"status": "ok", "mode": "point_read", "point": result}
        return {"status": "ok", "mode": "association_open"}

    def read_points(self, requests: List[Dict[str, Any]], *, use_get_many: bool = True) -> List[Dict[str, Any]]:
        if not self._client or not self._lib:
            raise ConfigError("DLMS client is not open")
        cosem_attribute = self._lib["cosem"].CosemAttribute
        obis_parser = self._lib["cosem"].Obis
        enum_cls = self._lib["enumerations"].CosemInterface
        parse_as_dlms_data = self._lib["utils"].parse_as_dlms_data

        attrs = [
            cosem_attribute(
                interface=enum_cls(int(item["class_id"])),
                instance=obis_parser.from_string(item["obis"]),
                attribute=int(item["attribute"]),
            )
            for item in requests
        ]

        if use_get_many and len(attrs) > 1 and hasattr(self._client, "get_many"):
            attr_with_selection = self._lib["cosem"].CosemAttributeWithSelection
            response = self._client.get_many([
                attr_with_selection(attribute=attribute, access_selection=None) for attribute in attrs
            ])
            result_items = getattr(response, "response_data", None) or getattr(response, "result", None) or []
            if not isinstance(result_items, list) or len(result_items) != len(requests):
                raise ReadError("DLMS get_many response shape is not recognized")
            out: List[Dict[str, Any]] = []
            for request, raw_item in zip(requests, result_items):
                data_bytes = getattr(raw_item, "data", None)
                if data_bytes is None and isinstance(raw_item, dict):
                    data_bytes = raw_item.get("data")
                if data_bytes is None:
                    raise ReadError("DLMS get_many item is missing data")
                out.append(self._record_from_data_bytes(request, bytes(data_bytes), parse_as_dlms_data))
            return out

        return [
            self._record_from_data_bytes(request, self._client.get(attr), parse_as_dlms_data)
            for request, attr in zip(requests, attrs)
        ]

    def list_association_objects(self, *, limit: int = 50) -> List[Dict[str, Any]]:
        request = {
            "name": "association_view",
            "obis": "0.0.40.0.0.255",
            "interface": "association_ln",
            "class_id": 15,
            "attribute": 2,
            "domain": "raw",
            "scaler": 1.0,
            "offset": 0.0,
            "engineering_unit": None,
        }
        result = self.read_points([request], use_get_many=False)[0]
        value = result.get("value")
        if not isinstance(value, list):
            return [{"raw": result.get("decoded")}]
        summary: List[Dict[str, Any]] = []
        for index, item in enumerate(value[:limit]):
            if isinstance(item, list) and len(item) >= 3:
                class_id = item[0]
                version = item[1]
                obis_value = self._normalize_obis_value(item[2])
                entry = {
                    "index": index,
                    "class_id": class_id,
                    "interface": self._interface_name_from_id(class_id),
                    "version": version,
                    "obis": obis_value,
                }
                if len(item) > 3:
                    entry["access_rights"] = self._safe_value(item[3])
                summary.append(entry)
            else:
                summary.append({"index": index, "raw": self._safe_value(item)})
        return summary

    def _record_from_data_bytes(self, request: Dict[str, Any], data_bytes: bytes, parser) -> Dict[str, Any]:
        try:
            parsed = parser(data_bytes)
        except Exception:
            parsed = data_bytes
        value = self._safe_value(parsed)
        return {
            "name": request["name"],
            "obis": request["obis"],
            "interface": request["interface"],
            "class_id": request["class_id"],
            "attribute": request["attribute"],
            "value": value,
            "raw_hex": data_bytes.hex(),
        }

    def _build_authentication(self):
        mode = self.config["auth_mode"]
        if mode == "none":
            return self._lib["NoSecurityAuthentication"]()
        secret = (self.config.get("password") or self.config.get("secret") or "").encode("utf-8")
        if mode == "lls":
            return self._lib["LowLevelSecurityAuthentication"](secret=secret)
        if mode == "hls_gmac":
            return self._lib["HighLevelSecurityGmacAuthentication"]()
        if mode == "hls_common":
            if not secret:
                raise ConfigError("password or secret is required for auth_mode=hls_common")
            return self._lib["HighLevelSecurityCommonAuthentication"](secret=secret)
        raise ConfigError(f"Unsupported auth_mode: {mode}")

    def _build_transport(self):
        transport = self.config["transport"]
        if transport == "tcp":
            io = self._lib["BlockingTcpIO"](
                host=self.config["host"],
                port=self.config["port"],
                timeout=int(self.config["timeout_seconds"]),
            )
            return self._lib["TcpTransport"](
                client_logical_address=int(self.config["client_logical_address"]),
                server_logical_address=int(self.config["server_logical_address"]),
                io=io,
                timeout=int(self.config["timeout_seconds"]),
            )
        if transport == "serial":
            io = self._lib["SerialIO"](
                port_name=self.config["serial_port"],
                baud_rate=int(self.config["baudrate"]),
                timeout=int(self.config["timeout_seconds"]),
            )
            return self._lib["HdlcTransport"](
                client_logical_address=int(self.config["client_logical_address"]),
                server_logical_address=int(self.config["server_logical_address"]),
                client_physical_address=self.config.get("client_physical_address"),
                server_physical_address=self.config.get("server_physical_address"),
                extended_addressing=bool(self.config.get("extended_addressing", False)),
                io=io,
                timeout=int(self.config["timeout_seconds"]),
            )
        if transport == "gateway":
            io = self._lib["BlockingTcpIO"](
                host=self.config["host"],
                port=self.config["port"],
                timeout=int(self.config["timeout_seconds"]),
            )
            return self._lib["HdlcTransport"](
                client_logical_address=int(self.config["client_logical_address"]),
                server_logical_address=int(self.config["server_logical_address"]),
                client_physical_address=self.config.get("client_physical_address"),
                server_physical_address=self.config.get("server_physical_address"),
                extended_addressing=bool(self.config.get("extended_addressing", False)),
                io=io,
                timeout=int(self.config["timeout_seconds"]),
            )
        raise ConfigError(f"Unsupported transport: {transport}")

    def _optional_bytes(self, value: Any) -> Optional[bytes]:
        if value in (None, ""):
            return None
        return bytes.fromhex(str(value).replace(" ", "").replace(":", ""))

    def _normalize_obis_value(self, value: Any) -> Any:
        if isinstance(value, (bytes, bytearray)) and len(value) == 6:
            return ".".join(str(int(b)) for b in value)
        return self._safe_value(value)

    def _safe_value(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, (bytes, bytearray)):
            raw = bytes(value)
            if len(raw) == 6:
                return ".".join(str(int(b)) for b in raw)
            if raw and all(chr(b) in string.printable and b not in {0x0b, 0x0c} for b in raw):
                return raw.decode("utf-8", errors="replace").rstrip("\x00")
            return raw.hex()
        if isinstance(value, list):
            return [self._safe_value(item) for item in value]
        if isinstance(value, tuple):
            return [self._safe_value(item) for item in value]
        if isinstance(value, dict):
            return {str(k): self._safe_value(v) for k, v in value.items()}
        return str(value)

    def _interface_name_from_id(self, class_id: Any) -> str:
        class_id = int(class_id)
        for _, (candidate_id, name) in INTERFACE_ALIASES.items():
            if candidate_id == class_id:
                return name.lower()
        return f"class_{class_id}"


class DLMSCosemConnector(BaseConnector):
    connector_id = "dlms_cosem"
    auth_type = "credentials"
    category = "ot"
    timeout_seconds = 15
    max_retries = 2
    client_factory = DlmsCosemLiveClient

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        self.disconnect()
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])
            self.config = normalized
            source = self.source(
                host=normalized.get("host") or normalized.get("serial_port") or "unknown",
                source_type="meter",
                vendor=str(normalized.get("vendor") or "generic"),
                extra={
                    "protocol": "dlms_cosem",
                    "transport": normalized["transport"],
                    "port": normalized.get("port"),
                    "client_logical_address": normalized["client_logical_address"],
                    "server_logical_address": normalized["server_logical_address"],
                    "server_physical_address": normalized.get("server_physical_address"),
                },
            )

            if normalized.get("dry_run"):
                self.client = {"mode": "dry_run", "config": normalized}
                self.connected = True
                log_event("info", "dlms_cosem.connect.dry_run", connector=self.connector_id, source=source)
                return True

            client = self.client_factory(normalized)
            (_result, meta) = self.with_retry(lambda: (client.open() or True))
            self.client = client
            self.connected = True
            log_event("info", "dlms_cosem.connect.success", connector=self.connector_id, source=source, attempts=meta["attempts"], elapsed_seconds=meta["elapsed_seconds"])
            return True
        except Exception as exc:
            log_event("error", "dlms_cosem.connect.failed", connector=self.connector_id, error=self._error_payload(exc), config=self._sanitize_for_log(dict(config or {})))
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
        source = self._last_source or self.source(source_type="meter", vendor="generic", extra={"protocol": "dlms_cosem"})
        try:
            effective = self._apply_profile(query)
            requests = self._normalize_read_requests(effective)
            domain = str(effective.get("domain") or requests[0].get("domain") or "raw") if requests else "raw"

            if effective.get("dry_run"):
                records = [self._dry_run_record(item, index=index + 1) for index, item in enumerate(requests)]
                return self.ok(source, domain, records, {"mode": "dry_run", "transport": self.config.get("transport"), "request_count": len(requests), "record_count": len(records), "profile": effective.get("profile"), "session": self._session_summary(), "addressing": self._query_trace(requests), "preflight_summary": self._preflight_summary()}, time.time() - start)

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
                "auth_mode": self.config.get("auth_mode"),
                "use_get_many": bool(self.config.get("use_get_many", True)),
                "session": self._session_summary(),
                "addressing": self._query_trace(requests),
                "preflight_summary": self._preflight_summary(),
            }
            elapsed = time.time() - start
            if records and issues:
                return self.partial(source, domain, records, metadata, elapsed, error={"code": "partial_read", "message": "Some DLMS/COSEM reads failed", "details": {"issues": issues}})
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
            return self.ok(source, domain, records, metadata, elapsed)
        except Exception as exc:
            error = self._error_payload(exc)
            log_event("error", "dlms_cosem.read.failed", connector=self.connector_id, source=source, error=error, query=self._sanitize_for_log(dict(query or {})))
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="meter", vendor="generic", extra={"protocol": "dlms_cosem"})
        try:
            if self.config.get("dry_run"):
                return self.ok(source, "raw", [{"test": "configured", "transport": self.config.get("transport"), "target": self.config.get("host") or self.config.get("serial_port"), "auth_mode": self.config.get("auth_mode")}], {"mode": "dry_run", "profiles": sorted(self.config.get("profiles", {}).keys()), "session": self._session_summary(), "preflight_summary": self._preflight_summary()}, time.time() - start)
            self._ensure_connected()
            health = self.client.ping(self.config.get("test_point"))
            return self.ok(source, "raw", [{"test": "connected", "transport": self.config.get("transport"), "target": self.config.get("host") or self.config.get("serial_port"), "auth_mode": self.config.get("auth_mode"), "health": health.get("status", "ok")}], {"protocol": "dlms_cosem", "health": self._sanitize_for_log(health), "session": self._session_summary(), "preflight_summary": self._preflight_summary()}, time.time() - start)
        except Exception as exc:
            error = self._error_payload(exc)
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="meter", vendor="generic", extra={"protocol": "dlms_cosem"})
        items: List[dict] = [{
            "type": "notes",
            "source": source,
            "transport": "DLMS/COSEM",
            "relation": [
                "DLMS/COSEM can expose an Association View, but semantic interpretation still depends on meter companion standard and vendor profile.",
                "This connector supports realistic local discovery: configured profiles, known read templates and optional live association object listing.",
                "OBIS codes, access rights and scaler/unit interpretation still require meter-specific documentation or field validation.",
                "Gateway mode here means HDLC over TCP via a device server or concentrator, not vendor-specific fleet management APIs.",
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
                "auth_mode": self.config.get("auth_mode"),
                "client_logical_address": self.config.get("client_logical_address"),
                "server_logical_address": self.config.get("server_logical_address"),
                "server_physical_address": self.config.get("server_physical_address"),
            })
        items.append({
            "type": "supported_transports",
            "items": [
                {"transport": "tcp", "note": "Direct DLMS wrapper over TCP (common meter/gateway IP mode)."},
                {"transport": "serial", "note": "HDLC over serial for optical head/RS-485 style access."},
                {"transport": "gateway", "note": "HDLC over TCP for terminal servers or DLMS concentrators exposing a TCP socket."},
            ],
        })
        items.append({
            "type": "common_objects",
            "items": [
                {"name": "clock", "interface": "clock", "obis": "0.0.1.0.0.255", "attribute": 2},
                {"name": "association_view", "interface": "association_ln", "obis": "0.0.40.0.0.255", "attribute": 2},
                {"name": "device_id_candidate", "interface": "data", "obis": "0.0.42.0.0.255", "attribute": 2},
                {"name": "serial_number_candidate", "interface": "data", "obis": "0.0.96.1.0.255", "attribute": 2},
                {"name": "active_energy_import_candidate", "interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2},
            ],
        })
        items.append({"type": "profiles", "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [], "note": "Profiles are the safest way to package validated OBIS lists per meter model."})
        items.append({
            "type": "session_semantics",
            "source": source,
            "transport": self.config.get("transport") if self.config else "tcp",
            "addressing": {
                "client_logical_address": self.config.get("client_logical_address") if self.config else 16,
                "server_logical_address": self.config.get("server_logical_address") if self.config else 1,
                "server_physical_address": self.config.get("server_physical_address") if self.config else None,
                "point_identity": ["interface/class_id", "obis", "attribute"],
            },
            "read_semantics": [
                "Semantic meaning still depends on the meter companion standard and vendor OBIS profile.",
                "Scaler and engineering_unit are caller metadata hints unless validated against a real meter object definition.",
                "Gateway mode means HDLC over TCP socket bridging, not a vendor fleet-management API.",
            ],
        })
        items.append({"type": "preflight_summary", "source": source, **self._preflight_summary()})
        if self.config.get("dry_run"):
            items.append({"type": "dry_run_preview", "items": [self._dry_run_record({"name": "meter_clock", "obis": "0.0.1.0.0.255", "interface": "clock", "class_id": 8, "attribute": 2, "domain": "raw", "scaler": 1.0, "offset": 0.0, "engineering_unit": None}, index=1), self._dry_run_record({"name": "energy_import_total", "obis": "1.0.1.8.0.255", "interface": "register", "class_id": 3, "attribute": 2, "domain": "energy", "scaler": 1.0, "offset": 0.0, "engineering_unit": "kWh"}, index=2)]})
        elif self.connected and self.client and hasattr(self.client, "list_association_objects"):
            try:
                items.append({"type": "association_view", "items": self.client.list_association_objects(limit=25)})
            except Exception as exc:
                items.append({"type": "association_view", "error": self._error_payload(exc)})
        return items


    def _session_summary(self) -> Dict[str, Any]:
        return {
            "transport": self.config.get("transport"),
            "target": self.config.get("host") or self.config.get("serial_port"),
            "port": self.config.get("port"),
            "auth_mode": self.config.get("auth_mode"),
            "client_logical_address": self.config.get("client_logical_address"),
            "server_logical_address": self.config.get("server_logical_address"),
            "server_physical_address": self.config.get("server_physical_address"),
            "use_get_many": bool(self.config.get("use_get_many", True)),
            "connected": bool(self.connected),
            "dry_run": bool(self.config.get("dry_run", False)),
        }

    def _preflight_summary(self) -> Dict[str, Any]:
        return {
            "mode": "config_only" if not self.connected or self.config.get("dry_run") else "association_open",
            "dependency_runtime": "dlms-cosem library plus transport-specific runtime access required for live sessions",
            "dependency_available": hasattr(self.client, "read_points") if self.client and not isinstance(self.client, dict) else bool(self.config.get("dry_run")),
            "addressing_ready": bool(self.config.get("client_logical_address") is not None and self.config.get("server_logical_address") is not None),
            "security_ready": self.config.get("auth_mode") != "hls_gmac" or bool(self.config.get("encryption_key_hex") and self.config.get("authentication_key_hex") and self.config.get("client_system_title_hex")),
            "known_profiles": sorted(self.config.get("profiles", {}).keys()),
        }

    def _query_trace(self, requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "request_count": len(requests),
            "obis": [str(item["obis"]) for item in requests],
            "interfaces": sorted({str(item["interface"]) for item in requests}),
            "class_ids": sorted({int(item["class_id"]) for item in requests}),
            "attributes": sorted({int(item["attribute"]) for item in requests}),
            "named_points": [item["name"] for item in requests],
        }

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        normalized = dict(config or {})
        normalized["transport"] = self._normalize_transport(normalized.get("transport", "tcp"))
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["vendor"] = str(normalized.get("vendor") or "generic")
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["request_timeout_seconds"] = self._coerce_float(normalized.get("request_timeout_seconds", normalized["timeout_seconds"]), field="request_timeout_seconds", minimum=0.1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 3.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["auth_mode"] = self._normalize_auth_mode(normalized.get("auth_mode", "none"))
        normalized["security_suite"] = self._coerce_int(normalized.get("security_suite", 0), field="security_suite", minimum=0, maximum=2)
        normalized["client_logical_address"] = self._coerce_int(normalized.get("client_logical_address", 16), field="client_logical_address", minimum=0, maximum=65535)
        normalized["server_logical_address"] = self._coerce_int(normalized.get("server_logical_address", 1), field="server_logical_address", minimum=0, maximum=65535)
        normalized["client_physical_address"] = self._coerce_optional_int(normalized.get("client_physical_address"), field="client_physical_address", minimum=0, maximum=65535)
        normalized["server_physical_address"] = self._coerce_optional_int(normalized.get("server_physical_address"), field="server_physical_address", minimum=0, maximum=65535)
        normalized["extended_addressing"] = self._coerce_bool(normalized.get("extended_addressing", False), field="extended_addressing")
        normalized["use_get_many"] = self._coerce_bool(normalized.get("use_get_many", True), field="use_get_many")
        normalized["read_max_points"] = self._coerce_int(normalized.get("read_max_points", 50), field="read_max_points", minimum=1, maximum=500)
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        normalized["test_point"] = self._normalize_optional_test_point(normalized.get("test_point"))

        for key in ["encryption_key_hex", "authentication_key_hex", "client_system_title_hex", "meter_system_title_hex"]:
            if normalized.get(key) not in (None, ""):
                normalized[key] = self._normalize_hex(normalized.get(key), field=key, even_length=True)

        if normalized["transport"] in {"tcp", "gateway"}:
            normalized["host"] = self._required_string(normalized.get("host"), field="host")
            default_port = 4059 if normalized["transport"] == "tcp" else 4059
            normalized["port"] = self._coerce_int(normalized.get("port", default_port), field="port", minimum=1, maximum=65535)
            normalized["serial_port"] = None
            normalized["baudrate"] = None
            if normalized["transport"] == "gateway" and normalized.get("server_physical_address") is None:
                raise ConfigError("server_physical_address is required for transport=gateway")
        else:
            normalized["host"] = None
            normalized["port"] = None
            normalized["serial_port"] = self._required_string(normalized.get("serial_port") or normalized.get("device"), field="serial_port")
            normalized["baudrate"] = self._coerce_int(normalized.get("baudrate", 9600), field="baudrate", minimum=1)
            if normalized.get("server_physical_address") is None:
                normalized["server_physical_address"] = 1

        if normalized["auth_mode"] == "lls" and not (normalized.get("password") or normalized.get("secret")):
            raise ConfigError("password or secret is required for auth_mode=lls")
        if normalized["auth_mode"] == "hls_gmac":
            for key in ["encryption_key_hex", "authentication_key_hex", "client_system_title_hex"]:
                if normalized.get(key) in (None, ""):
                    raise ConfigError(f"{key} is required for auth_mode=hls_gmac")
        if normalized["auth_mode"] == "hls_common" and not (normalized.get("password") or normalized.get("secret")):
            raise ConfigError("password or secret is required for auth_mode=hls_common")

        return normalized

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", self.config.get("dry_run", False)), field="dry_run")
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profile = (self.config.get("profiles") or {}).get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        merged["dry_run"] = self._coerce_bool(merged.get("dry_run", self.config.get("dry_run", False)), field="dry_run")
        return merged

    def _normalize_read_requests(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_requests = query.get("reads")
        if raw_requests is None and query.get("points") is not None:
            raw_requests = query.get("points")
        if raw_requests is None:
            if (query.get("obis") or query.get("logical_name")) is None and query.get("interface") is None and query.get("class_id") is None:
                raw_requests = [{"interface": "register", "obis": "1.0.1.8.0.255", "attribute": 2, "name": "active_energy_import_total", "domain": "energy"}]
            else:
                raw_requests = [query]
        if isinstance(raw_requests, str):
            try:
                raw_requests = json.loads(raw_requests)
            except json.JSONDecodeError as exc:
                raise ConfigError("reads/points must be a list or JSON array string") from exc
        if not isinstance(raw_requests, list):
            raise ConfigError("reads/points must be a list")
        requests = [self._normalize_point_request(item if isinstance(item, dict) else {"obis": item}, query_defaults=query) for item in raw_requests]
        if not requests:
            raise ConfigError("At least one DLMS/COSEM read is required")
        max_points = int(self.config.get("read_max_points", 50)) if self.config else 50
        if len(requests) > max_points:
            raise ConfigError(f"Requested {len(requests)} points but read_max_points is {max_points}")
        return requests

    def _normalize_point_request(self, payload: Dict[str, Any], *, query_defaults: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        query_defaults = dict(query_defaults or {})
        item = {**query_defaults, **dict(payload or {})}
        for key in ["profile", "reads", "points"]:
            item.pop(key, None)
        obis = self._required_string(item.get("obis") or item.get("logical_name"), field="obis")
        class_id, interface = self._normalize_interface(item.get("interface"), item.get("class_id"))
        attribute = self._coerce_int(item.get("attribute", 2), field="attribute", minimum=1, maximum=255)
        domain = self._normalize_domain(item.get("domain", "raw"))
        scale = self._coerce_float(item.get("scaler", item.get("scale", 1.0)), field="scale")
        offset = self._coerce_float(item.get("offset", 0.0), field="offset")
        engineering_unit = self._optional_string(item.get("engineering_unit") or item.get("unit") or item.get("measurement_unit"))
        name = self._optional_string(item.get("name")) or f"{interface}_{obis}_{attribute}"
        return {"name": name, "obis": self._normalize_obis(obis), "interface": interface, "class_id": class_id, "attribute": attribute, "domain": domain, "scaler": scale, "offset": offset, "engineering_unit": engineering_unit}

    def _read_with_reconnect(self, requests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        def _do_read():
            return self.client.read_points(requests, use_get_many=bool(self.config.get("use_get_many", True)))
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
            raise ReadError("DLMS client must return a list of read payloads")
        if len(payloads) != len(requests):
            raise ReadError(f"DLMS client returned {len(payloads)} results for {len(requests)} requests")
        normalized: List[Dict[str, Any]] = []
        for payload in payloads:
            if not isinstance(payload, dict):
                raise ReadError("Each DLMS payload must be an object")
            normalized.append(payload)
        return normalized

    def _record_from_result(self, request: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
        raw_value = payload.get("value")
        decoded = self._apply_scale_offset(raw_value, request["scaler"], request["offset"])
        record = {
            "name": request["name"],
            "obis": request["obis"],
            "interface": request["interface"],
            "class_id": int(payload.get("class_id", request["class_id"])),
            "attribute": int(payload.get("attribute", request["attribute"])),
            "value": decoded,
            "raw": self._normalize_value(raw_value),
            "decoded": self._normalize_value(decoded),
            "quality": str(payload.get("quality") or "good"),
            "source_timestamp": payload.get("source_timestamp") or self.now_iso(),
        }
        if payload.get("raw_hex") not in (None, ""):
            record["raw_hex"] = str(payload.get("raw_hex"))
        if request.get("engineering_unit"):
            record["engineering_unit"] = request["engineering_unit"]
        return record

    def _dry_run_record(self, request: Dict[str, Any], *, index: int) -> Dict[str, Any]:
        interface = request["interface"]
        if interface in {"clock"}:
            value: Any = self.now_iso()
        elif interface in {"register", "extended_register", "demand_register"}:
            value = round(index * 123.45, 3)
        elif interface in {"association_ln", "association_sn"}:
            value = [[3, 0, [1, 0, 1, 8, 0, 255]], [8, 0, [0, 0, 1, 0, 0, 255]]]
        else:
            value = f"SIM-{request['obis']}"
        decoded = self._apply_scale_offset(value, request.get("scaler", 1.0), request.get("offset", 0.0))
        record = {"name": request["name"], "obis": request["obis"], "interface": request["interface"], "class_id": request["class_id"], "attribute": request["attribute"], "value": self._normalize_value(decoded), "raw": self._normalize_value(value), "decoded": self._normalize_value(decoded), "quality": "simulated", "source_timestamp": self.now_iso()}
        if request.get("engineering_unit"):
            record["engineering_unit"] = request["engineering_unit"]
        return record

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _reconnect(self) -> None:
        if not self.config:
            raise ConfigError("No saved configuration to reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        log_event("warning", "dlms_cosem.reconnect.attempt", connector=self.connector_id, source=self._last_source)
        self.disconnect()
        if not self.connect(reconnect_config):
            raise TransientConnectionError("Reconnection to DLMS/COSEM meter failed", details={"source": self._last_source})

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

    def _normalize_optional_test_point(self, value: Any) -> Optional[Dict[str, Any]]:
        if value in (None, ""):
            return None
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError("test_point must be an object or JSON object string") from exc
        if not isinstance(value, dict):
            raise ConfigError("test_point must be an object")
        return self._normalize_point_request(value)

    def _normalize_transport(self, value: Any) -> str:
        raw = str(value or "tcp").strip().lower().replace(" ", "_")
        normalized = TRANSPORT_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("transport must be one of: tcp, serial, gateway")
        return normalized

    def _normalize_auth_mode(self, value: Any) -> str:
        raw = str(value or "none").strip().lower().replace(" ", "_")
        normalized = AUTH_MODE_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("auth_mode must be one of: none, lls, hls_gmac, hls_common")
        return normalized

    def _normalize_interface(self, interface: Any, class_id: Any) -> Tuple[int, str]:
        if interface not in (None, ""):
            alias = str(interface).strip().lower().replace(" ", "_")
            mapped = INTERFACE_ALIASES.get(alias)
            if not mapped:
                raise ConfigError(f"Unsupported interface: {interface}")
            parsed_id = mapped[0]
            if class_id not in (None, "") and int(class_id) != parsed_id:
                raise ConfigError(f"class_id {class_id} does not match interface {mapped[1].lower()} (expected {parsed_id})")
            return parsed_id, mapped[1].lower()
        if class_id in (None, ""):
            raise ConfigError("Provide interface or class_id for each DLMS read")
        parsed_id = self._coerce_int(class_id, field="class_id", minimum=1)
        for _, (candidate_id, name) in INTERFACE_ALIASES.items():
            if candidate_id == parsed_id:
                return parsed_id, name.lower()
        return parsed_id, f"class_{parsed_id}"

    def _normalize_obis(self, value: str) -> str:
        parts = value.replace("-", ".").replace(":", ".").split(".")
        if len(parts) not in {5, 6}:
            raise ConfigError("obis must have 5 or 6 numeric parts")
        try:
            numbers = [int(part) for part in parts if part != ""]
        except ValueError as exc:
            raise ConfigError("obis must contain only integers") from exc
        if len(numbers) == 5:
            numbers.append(255)
        if len(numbers) != 6 or any(n < 0 or n > 255 for n in numbers):
            raise ConfigError("each obis part must be between 0 and 255")
        return ".".join(str(n) for n in numbers)

    def _normalize_hex(self, value: Any, *, field: str, even_length: bool = True) -> str:
        text = str(value).strip().replace(" ", "").replace(":", "")
        if not text:
            raise ConfigError(f"{field} must not be empty")
        try:
            bytes.fromhex(text)
        except ValueError as exc:
            raise ConfigError(f"{field} must be a valid hexadecimal string") from exc
        if even_length and len(text) % 2 != 0:
            raise ConfigError(f"{field} must have even-length hex")
        return text.lower()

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

    def _public_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        return {"name": request.get("name"), "obis": request.get("obis"), "interface": request.get("interface"), "class_id": request.get("class_id"), "attribute": request.get("attribute")}

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        code = getattr(exc, "code", None)
        if code:
            if code == "config_error" and str(exc) == "Connector is not connected":
                code = "not_connected"
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "connector_error", "message": str(exc) or exc.__class__.__name__, "details": {"exception_type": exc.__class__.__name__}}

    def _sanitize_for_log(self, value: Any) -> Any:
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                out[str(k)] = "***" if str(k) in {"password", "secret", "encryption_key_hex", "authentication_key_hex"} and v else self._sanitize_for_log(v)
            return out
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        return value

    def _normalize_value(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, bytes):
            raw = value
            if len(raw) == 6:
                return ".".join(str(int(b)) for b in raw)
            if raw and all(chr(b) in string.printable and b not in {0x0b, 0x0c} for b in raw):
                return raw.decode("utf-8", errors="replace").rstrip("\x00")
            return raw.hex()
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

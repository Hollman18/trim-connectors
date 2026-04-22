from __future__ import annotations

import importlib
import json
import struct
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from core.base_connector import BaseConnector
from core.errors import ConfigError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception

TRANSPORT_ALIASES = {
    "udp": "udp",
    "fins_udp": "udp",
    "tcp": "tcp",
    "fins_tcp": "tcp",
}

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}

BYTE_ORDER_ALIASES = {
    None: "big",
    "": "big",
    "big": "big",
    "be": "big",
    "little": "little",
    "le": "little",
}

AREA_ALIASES = {
    "cio": "cio",
    "c": "cio",
    "wr": "work",
    "w": "work",
    "work": "work",
    "hr": "holding",
    "h": "holding",
    "holding": "holding",
    "ar": "auxiliary",
    "a": "auxiliary",
    "aux": "auxiliary",
    "auxiliary": "auxiliary",
    "dm": "dm",
    "d": "dm",
    "data_memory": "dm",
    "data memory": "dm",
    "em": "em",
    "extended": "em",
    "extended_memory": "em",
    "extended memory": "em",
    "timer": "timer",
    "timers": "timer",
    "counter": "counter",
    "counters": "counter",
}

AREA_FALLBACK_CODES = {
    "cio": 0xB0,
    "work": 0xB1,
    "holding": 0xB2,
    "auxiliary": 0xB3,
    "dm": 0x82,
    "counter": 0x89,
    "timer": 0x09,
}

DATATYPE_ALIASES = {
    "bit": "bool",
    "bool": "bool",
    "boolean": "bool",
    "word": "uint16",
    "uint16": "uint16",
    "int16": "int16",
    "short": "int16",
    "dword": "uint32",
    "uint32": "uint32",
    "int32": "int32",
    "float": "float32",
    "real": "float32",
    "float32": "float32",
    "string": "string",
    "ascii": "string",
    "text": "string",
    "bytes": "bytes",
    "raw": "bytes",
}

WORD_DATATYPES = {"uint16": 1, "int16": 1, "uint32": 2, "int32": 2, "float32": 2}
BIT_DATATYPES = {"bool": 1}
VARIABLE_DATATYPES = {"string", "bytes"}


class OmronFinsConnector(BaseConnector):
    connector_id = "omron_fins"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 10
    max_retries = 2

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._modules: Dict[str, Any] = {}
        self._last_connect_error: Dict[str, Any] | None = None
        self._client_lock = threading.Lock()

    def connect(self, config: dict) -> bool:
        try:
            self.disconnect()
            resolved = self.resolve_config(dict(config or {}))
            self.config = self._validate_config(resolved)
            self.timeout_seconds = self.config["timeout_seconds"]
            self.retry_policy.max_retries = self.config["max_retries"]
            self.retry_policy.total_time_budget_seconds = max(float(self.timeout_seconds), 1.0)
            self._last_connect_error = None

            source = self.source(
                host=self.config["host"],
                source_type=self.config["source_type"],
                vendor=self.config["vendor"],
                extra={
                    "port": self.config["port"],
                    "transport": self.config["transport"],
                    "destination_network": self.config["destination_network"],
                    "destination_node": self.config["destination_node"],
                    "destination_unit": self.config["destination_unit"],
                    "source_network": self.config["source_network"],
                    "source_node": self.config["source_node"],
                    "source_unit": self.config["source_unit"],
                },
            )

            if self.config["dry_run"]:
                self.client = {"mode": "dry_run", "transport": self.config["transport"]}
                self.connected = True
                log_event("info", "omron_fins.connect.dry_run", connector=self.connector_id, source=source)
                return True

            modules = self._load_fins_modules()
            client = self._build_client(modules)
            self._apply_node_configuration(client)

            def _do_connect():
                self._connect_client(client)
                return True

            (_result, meta) = self.with_retry(_do_connect)
            self.client = client
            self.connected = True
            log_event(
                "info",
                "omron_fins.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="connect_failed")
            self._last_connect_error = error_payload
            log_event("error", "omron_fins.connect.failed", connector=self.connector_id, error=error_payload, config=self._sanitize_payload(config))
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

    def _profile_summary(self) -> List[Dict[str, Any]]:
        profiles = self.config.get("profiles", {}) if self.config else {}
        summary: List[Dict[str, Any]] = []
        for name in sorted(profiles.keys()):
            profile = profiles[name]
            defaults = dict(profile.get("defaults", {}))
            summary.append({
                "name": name,
                "point_count": len(profile.get("points", [])),
                "domain": profile.get("domain", defaults.get("domain", "raw")),
                "byte_order": defaults.get("byte_order", self.config.get("byte_order", "big")),
            })
        return summary

    def _preflight_summary(self, mode: str) -> Dict[str, Any]:
        config = self.config or {}
        return {
            "mode": mode,
            "executed": True,
            "transport": config.get("transport", "udp"),
            "host": config.get("host"),
            "port": config.get("port", 9600),
            "timeout_seconds": config.get("timeout_seconds", self.timeout_seconds),
            "max_retries": config.get("max_retries", self.max_retries),
            "byte_order": config.get("byte_order", "big"),
            "connected": bool(self.connected and self.client and not isinstance(self.client, dict)) if mode == "live" else bool(config.get("dry_run", False)),
            "destination": {
                "network": config.get("destination_network"),
                "node": config.get("destination_node"),
                "unit": config.get("destination_unit"),
            },
            "source": {
                "network": config.get("source_network"),
                "node": config.get("source_node"),
                "unit": config.get("source_unit"),
            },
            "profile_count": len(config.get("profiles", {})),
            "profiles_preview": self._profile_summary()[:5],
            "limitations": [
                "Generic FINS does not provide universal symbolic browse.",
                "Real validation still depends on reachable PLCs, correct node settings and known memory maps.",
            ],
        }

    def _single_query_trace(self, point: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "mode": "single",
            "point": {
                "name": point["name"],
                "address": point["address"],
                "area": point["area"],
                "bank": point["bank"],
                "word": point["word"],
                "bit": point.get("bit"),
                "datatype": point["datatype"],
                "read_words": point["read_words"],
            },
        }

    def _points_query_trace(self, normalized: Dict[str, Any], grouped: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "mode": "points",
            "profile": normalized.get("profile"),
            "point_names": [point["name"] for point in normalized["points"]],
            "request_groups": [
                {
                    "area": group["area"],
                    "bank": group["bank"],
                    "word_start": group["word_start"],
                    "word_end": group["word_end"] - 1,
                    "word_count": group["word_count"],
                    "points": [point["name"] for point in group["points"]],
                }
                for group in grouped
            ],
        }

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="omron")
        try:
            effective_query = self._apply_profile(query)
            normalized = self._validate_query(effective_query)
            if normalized["mode"] == "points":
                payload = self._read_points(normalized, source, dry_run=normalized["dry_run"])
            else:
                payload = self._read_single(normalized["point"], source, dry_run=normalized["dry_run"])
            payload["elapsed_seconds"] = round(float(time.time() - start), 3)
            log_event(
                "info",
                "omron_fins.read.ok",
                connector=self.connector_id,
                source=source,
                mode=normalized["mode"],
                point_count=len(normalized.get("points", [])) if normalized["mode"] == "points" else 1,
                elapsed_seconds=payload["elapsed_seconds"],
            )
            return payload
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="read_error")
            log_event(
                "error",
                "omron_fins.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_payload(query),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="omron")
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config.get("host"),
                        "port": self.config.get("port"),
                        "transport": self.config.get("transport"),
                    }],
                    {
                        "mode": "dry_run",
                        "library": "fins",
                        "profiles": sorted(self.config.get("profiles", {}).keys()),
                        "profile_summaries": self._profile_summary(),
                        "supported_transports": ["udp", "tcp"],
                        "preflight_summary": self._preflight_summary("dry_run"),
                    },
                    time.time() - start,
                )

            if not self.connected or not self.client:
                error_payload = self._last_connect_error or {"code": "connect_failed", "message": "Connection test failed", "details": {}}
                return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

            identity = self._safe_identity()
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self.config.get("host"),
                    "port": self.config.get("port"),
                    "transport": self.config.get("transport"),
                    "connected": True,
                }],
                {
                    "mode": "live",
                    "library": "fins",
                    "profiles": sorted(self.config.get("profiles", {}).keys()),
                    "profile_summaries": self._profile_summary(),
                    "identity": identity,
                    "preflight_summary": self._preflight_summary("live"),
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="connect_failed")
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="plc", vendor="omron")
        return [
            {
                "type": "support_scope",
                "source": source,
                "library": "fins",
                "protocol": "Omron FINS",
                "transports": ["udp", "tcp"],
                "supported_operations": ["connect", "test", "read", "discover"],
            },
            {
                "type": "addressing",
                "supported_areas": ["cio", "work", "holding", "auxiliary", "dm", "em", "timer", "counter"],
                "examples": [
                    "DM100",
                    "D100",
                    "DM100.3",
                    "CIO0",
                    "CIO0.01",
                    "WR10",
                    "HR20",
                    "AR50",
                    "EM0:100",
                    "Explicit query: area=dm|cio|work|holding|auxiliary|em|timer|counter with word/bit/bank",
                ],
            },
            {
                "type": "datatypes",
                "supported": ["bool", "uint16", "int16", "uint32", "int32", "float32", "string", "bytes"],
                "notes": [
                    "Numeric datatypes are word-based and use Omron big-endian word ordering by default.",
                    "string and bytes require explicit count/size.",
                    "bool supports bit addressing using address suffix like DM100.3 or explicit bit field.",
                ],
            },
            {
                "type": "profiles",
                "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
                "profile_summaries": self._profile_summary(),
                "note": "Profiles are validated named point lists for known PLC memory maps.",
            },
            {
                "type": "preflight",
                "summary": self._preflight_summary("dry_run" if self.config.get("dry_run") else "live") if self.config else self._preflight_summary("live"),
            },
            {
                "type": "limitations",
                "items": [
                    "This connector reads known Omron FINS memory addresses; it does not browse symbolic tags automatically.",
                    "Generic FINS discovery is limited because PLC programs do not expose a universal tag catalog over FINS.",
                    "EM bank coverage depends on the target PLC and memory configuration.",
                    "Write operations are intentionally not implemented in this connector.",
                    "Live validation still requires a reachable Omron PLC, correct node settings and real addresses.",
                ],
            },
        ]

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        self.require(config, ["host"])
        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("host must not be empty")

        transport = self._normalize_transport(config.get("transport", "udp"))
        port_default = 9600
        port = self._coerce_int(config.get("port", port_default), field="port", minimum=1, maximum=65535)
        timeout_seconds = self._coerce_float(config.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1, maximum=120.0)
        max_retries = self._coerce_int(config.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        destination_network = self._coerce_int(config.get("destination_network", config.get("dna", 0)), field="destination_network", minimum=0, maximum=255)
        destination_node = self._coerce_int(config.get("destination_node", config.get("da1", config.get("plc_node", 0))), field="destination_node", minimum=0, maximum=255)
        destination_unit = self._coerce_int(config.get("destination_unit", config.get("da2", 0)), field="destination_unit", minimum=0, maximum=255)
        source_network = self._coerce_int(config.get("source_network", config.get("sna", 0)), field="source_network", minimum=0, maximum=255)
        source_node = self._coerce_int(config.get("source_node", config.get("sa1", config.get("client_node", 0))), field="source_node", minimum=0, maximum=255)
        source_unit = self._coerce_int(config.get("source_unit", config.get("sa2", 0)), field="source_unit", minimum=0, maximum=255)
        icf = self._coerce_int(config.get("icf", 0x80), field="icf", minimum=0, maximum=255)
        gct = self._coerce_int(config.get("gct", 2), field="gct", minimum=0, maximum=255)
        service_id = self._coerce_int(config.get("service_id", 0), field="service_id", minimum=0, maximum=255)
        vendor = str(config.get("vendor") or "omron")
        source_type = str(config.get("source_type") or "plc")
        dry_run = self._coerce_bool(config.get("dry_run", False), field="dry_run")
        byte_order = self._normalize_byte_order(config.get("byte_order", "big"))
        profiles = self._validate_profiles(config.get("profiles"))

        return {
            **dict(config),
            "host": host,
            "transport": transport,
            "port": port,
            "timeout_seconds": timeout_seconds,
            "max_retries": max_retries,
            "destination_network": destination_network,
            "destination_node": destination_node,
            "destination_unit": destination_unit,
            "source_network": source_network,
            "source_node": source_node,
            "source_unit": source_unit,
            "icf": icf,
            "gct": gct,
            "service_id": service_id,
            "vendor": vendor,
            "source_type": source_type,
            "dry_run": dry_run,
            "byte_order": byte_order,
            "profiles": profiles,
        }

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, "", {}):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be an object or JSON object string") from exc
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        validated: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            defaults = profile.get("defaults", {})
            if defaults not in ({}, None) and not isinstance(defaults, dict):
                raise ConfigError(f"profile {name} defaults must be an object")
            points = profile.get("points")
            if not isinstance(points, list) or not points:
                raise ConfigError(f"profile {name} must define a non-empty points list")
            validated[str(name)] = {
                "name": str(name),
                "domain": str(profile.get("domain") or "raw"),
                "defaults": dict(defaults or {}),
                "points": list(points),
            }
        return validated

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profile = self.config.get("profiles", {}).get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile.get("defaults", {}))
        merged.update({"points": profile.get("points", [])})
        merged.setdefault("domain", profile.get("domain", "raw"))
        merged.update(effective)
        merged["profile"] = str(profile_name)
        return merged

    def _validate_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        dry_run = self._coerce_bool(query.get("dry_run", self.config.get("dry_run", False)), field="dry_run")
        if query.get("points") is not None:
            points = query.get("points")
            if not isinstance(points, list) or not points:
                raise ConfigError("points must be a non-empty list")
            domain = self._normalize_domain(query.get("domain", "raw"))
            normalized_points = [self._normalize_point(point, index=index, inherited_domain=domain) for index, point in enumerate(points)]
            return {"mode": "points", "points": normalized_points, "dry_run": dry_run, "profile": query.get("profile")}
        if dry_run and query.get("address") in (None, "") and query.get("area") in (None, ""):
            query = {**query, "address": "DM100", "datatype": query.get("datatype", "uint16")}
        point = self._normalize_point(query, index=0, inherited_domain=self._normalize_domain(query.get("domain", "raw")))
        return {"mode": "single", "point": point, "dry_run": dry_run}

    def _normalize_point(self, point: Dict[str, Any], *, index: int, inherited_domain: str) -> Dict[str, Any]:
        if not isinstance(point, dict):
            raise ConfigError(f"point at index {index} must be an object")
        if point.get("address") not in (None, ""):
            normalized = self._parse_address(str(point["address"]))
        else:
            normalized = self._parse_explicit_address(point)

        datatype = self._normalize_datatype(point.get("datatype", normalized.get("datatype")))
        byte_order = self._normalize_byte_order(point.get("byte_order", self.config.get("byte_order", "big")))
        string_encoding = self._normalize_string_encoding(point.get("string_encoding", "ascii"))
        string_strip = self._coerce_bool(point.get("string_strip", True), field="string_strip")

        if datatype in VARIABLE_DATATYPES:
            declared_count = point.get("count", point.get("size"))
            if declared_count in (None, ""):
                raise ConfigError(f"point at index {index} requires count/size for datatype {datatype}")
            declared_count = self._coerce_int(declared_count, field="count", minimum=1, maximum=2048)
            read_words = (declared_count + 1) // 2
        else:
            read_words = self._datatype_words(datatype)
            if point.get("count") not in (None, "") and self._coerce_int(point.get("count"), field="count", minimum=1) != read_words:
                raise ConfigError(f"datatype {datatype} requires count={read_words}")
            declared_count = read_words

        if normalized["bit"] is not None and datatype != "bool":
            raise ConfigError("bit addressing is only valid for datatype bool")
        if normalized["area"] in {"timer", "counter"} and normalized.get("bit") is not None:
            raise ConfigError("timer/counter areas do not support bit addressing in this connector")

        name = str(point.get("name") or normalized.get("address") or f"point_{index}")
        domain = self._normalize_domain(point.get("domain", inherited_domain))
        scale = self._coerce_float(point.get("scale", 1.0), field="scale")
        offset = self._coerce_float(point.get("offset", 0.0), field="offset")

        return {
            "name": name,
            "address": normalized["address"],
            "area": normalized["area"],
            "bank": normalized.get("bank", 0),
            "word": normalized["word"],
            "bit": normalized.get("bit"),
            "datatype": datatype,
            "count": declared_count,
            "read_words": read_words,
            "domain": domain,
            "scale": scale,
            "offset": offset,
            "string_encoding": string_encoding,
            "string_strip": string_strip,
            "engineering_unit": None if point.get("engineering_unit") in (None, "") else str(point.get("engineering_unit")),
            "byte_order": byte_order,
            "point_index": index,
        }

    def _parse_explicit_address(self, point: Dict[str, Any]) -> Dict[str, Any]:
        area = self._normalize_area(point.get("area"))
        bank = self._coerce_int(point.get("bank", 0), field="bank", minimum=0, maximum=15)
        word = self._coerce_int(point.get("word", point.get("start", 0)), field="word", minimum=0, maximum=32767)
        bit_value = point.get("bit")
        bit = None if bit_value in (None, "") else self._coerce_int(bit_value, field="bit", minimum=0, maximum=15)
        if area != "em":
            bank = 0
        inferred_datatype = "bool" if bit is not None else "uint16"
        address = self._format_explicit_address(area, word, bit, bank)
        return {
            "address": address,
            "area": area,
            "bank": bank,
            "word": word,
            "bit": bit,
            "datatype": inferred_datatype,
        }

    def _parse_address(self, raw_address: str) -> Dict[str, Any]:
        address = raw_address.strip().upper()
        if not address:
            raise ConfigError("address must not be empty")

        if address.startswith("EM"):
            return self._parse_em_address(address)

        prefixes = ["CIO", "WR", "HR", "AR", "DM", "D", "T", "CNT", "C"]
        for prefix in prefixes:
            if address.startswith(prefix):
                remainder = address[len(prefix):]
                area = {
                    "CIO": "cio",
                    "WR": "work",
                    "HR": "holding",
                    "AR": "auxiliary",
                    "DM": "dm",
                    "D": "dm",
                    "T": "timer",
                    "CNT": "counter",
                    "C": "counter",
                }[prefix]
                return self._parse_simple_address(area, address, remainder)
        raise ConfigError(f"Unsupported Omron FINS address format: {raw_address}")

    def _parse_em_address(self, address: str) -> Dict[str, Any]:
        remainder = address[2:]
        if ":" in remainder:
            bank_text, rest = remainder.split(":", 1)
        else:
            bank_text, rest = "0", remainder
        bank = self._coerce_int(bank_text, field="bank", minimum=0, maximum=15)
        parsed = self._parse_simple_address("em", address, rest, bank=bank)
        parsed["bank"] = bank
        return parsed

    def _parse_simple_address(self, area: str, original: str, remainder: str, bank: int = 0) -> Dict[str, Any]:
        if not remainder:
            raise ConfigError(f"Invalid Omron address: {original}")
        if "." in remainder:
            word_text, bit_text = remainder.split(".", 1)
            word = self._coerce_int(word_text, field="word", minimum=0, maximum=32767)
            bit = self._coerce_int(bit_text, field="bit", minimum=0, maximum=15)
            datatype = "bool"
        else:
            word = self._coerce_int(remainder, field="word", minimum=0, maximum=32767)
            bit = None
            datatype = "uint16"
        return {
            "address": original,
            "area": area,
            "bank": bank,
            "word": word,
            "bit": bit,
            "datatype": datatype,
        }

    def _format_explicit_address(self, area: str, word: int, bit: Optional[int], bank: int) -> str:
        if area == "em":
            base = f"EM{bank}:{word}"
        else:
            base = {
                "cio": "CIO",
                "work": "WR",
                "holding": "HR",
                "auxiliary": "AR",
                "dm": "DM",
                "task": "TK",
                "timer": "T",
                "counter": "CNT",
            }[area] + str(word)
        return f"{base}.{bit}" if bit is not None else base

    def _read_single(self, point: Dict[str, Any], source: Dict[str, Any], *, dry_run: bool) -> dict:
        if dry_run:
            record = self._dry_run_record(point)
            return self.ok(source, point["domain"], [record], {"mode": "dry_run", "address": point["address"], "datatype": point["datatype"], "read_words": point["read_words"], "record_count": 1, "query_trace": self._single_query_trace(point), "preflight_summary": self._preflight_summary("dry_run")})
        raw_bytes, retry_meta = self._read_point_bytes(point)
        record = self._record_from_point(point, raw_bytes)
        return self.ok(source, point["domain"], [record], {"mode": "live", "address": point["address"], "datatype": point["datatype"], "read_words": point["read_words"], "record_count": 1, "query_trace": self._single_query_trace(point), "preflight_summary": self._preflight_summary("live"), **retry_meta})

    def _read_points(self, normalized: Dict[str, Any], source: Dict[str, Any], *, dry_run: bool) -> dict:
        records: List[Dict[str, Any]] = []
        grouped = self._group_points(normalized["points"])
        attempts = 0
        retried = False
        for group in grouped:
            if dry_run:
                block = self._dry_run_block(group)
            else:
                block, retry_meta = self._read_group(group)
                attempts += int(retry_meta.get("attempts", 1))
                retried = retried or bool(retry_meta.get("retried", False))
            for point in group["points"]:
                offset = (point["word"] - group["word_start"]) * 2
                size = 2 if point["datatype"] == "bool" and point["bit"] is not None else self._payload_bytes_for_point(point)
                raw_bytes = block[offset: offset + size]
                records.append(self._record_from_point(point, raw_bytes, simulated=dry_run))
        domain = records[0]["domain"] if records and all(record["domain"] == records[0]["domain"] for record in records) else "raw"
        metadata = {
            "mode": "dry_run" if dry_run else "live",
            "read_mode": "points",
            "point_count": len(normalized["points"]),
            "grouped_requests": len(grouped),
            "attempts": attempts or 1,
            "retried": retried,
            "record_count": len(records),
            "query_trace": self._points_query_trace(normalized, grouped),
            "preflight_summary": self._preflight_summary("dry_run" if dry_run else "live"),
        }
        if normalized.get("profile"):
            metadata["profile"] = normalized["profile"]
        return self.ok(source, domain, records, metadata)

    def _group_points(self, points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sorted_points = sorted(points, key=lambda item: (item["area"], item["bank"], item["word"], item["read_words"]))
        groups: List[Dict[str, Any]] = []
        for point in sorted_points:
            start_word = point["word"]
            end_word = start_word + max(point["read_words"], 1)
            if groups:
                current = groups[-1]
                same_space = current["area"] == point["area"] and current["bank"] == point["bank"]
                contiguous = start_word <= current["word_end"]
                if same_space and contiguous:
                    current["points"].append(point)
                    current["word_end"] = max(current["word_end"], end_word)
                    current["word_count"] = current["word_end"] - current["word_start"]
                    continue
            groups.append({
                "area": point["area"],
                "bank": point["bank"],
                "word_start": start_word,
                "word_end": end_word,
                "word_count": max(point["read_words"], 1),
                "points": [point],
            })
        return groups

    def _read_group(self, group: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        synthetic_point = {
            "area": group["area"],
            "bank": group["bank"],
            "word": group["word_start"],
            "bit": None,
            "read_words": group["word_count"],
            "address": f"{group['area']}:{group['bank']}:{group['word_start']}",
            "datatype": "bytes",
            "count": group["word_count"] * 2,
        }
        return self._read_point_bytes(synthetic_point)

    def _read_point_bytes(self, point: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        self._ensure_connected()

        def _do_read():
            memory_area = self._memory_area_code(point["area"], point.get("bank", 0))
            address_bytes = self._address_bytes(point["word"], point.get("bit"))
            count = 1 if point.get("bit") is not None else int(point["read_words"])
            with self._client_lock:
                response = self.client.memory_area_read(memory_area, address_bytes, count)
            payload = self._extract_response_payload(response)
            expected = 1 if point.get("bit") is not None else self._payload_bytes_for_point(point)
            if len(payload) < expected:
                raise ReadError(f"Response shorter than expected for {point['address']}: expected {expected} bytes, got {len(payload)}")
            return payload[:expected]

        try:
            return self.with_retry(_do_read)
        except Exception as exc:
            if not is_transient_exception(exc):
                raise
            self._reconnect()
            return self.with_retry(_do_read)

    def _record_from_point(self, point: Dict[str, Any], raw_bytes: bytes, simulated: bool = False) -> Dict[str, Any]:
        decoded = self._decode_value(point, raw_bytes, simulated=simulated)
        record = {
            "name": point["name"],
            "address": point["address"],
            "area": point["area"],
            "bank": point["bank"],
            "word": point["word"],
            "bit": point["bit"],
            "datatype": point["datatype"],
            "value": decoded,
            "decoded": decoded,
            "raw": list(raw_bytes),
            "quality": "simulated" if simulated else "good",
            "domain": point["domain"],
        }
        if point.get("engineering_unit"):
            record["engineering_unit"] = point["engineering_unit"]
        if point["datatype"] == "string":
            record["string_encoding"] = point["string_encoding"]
        return record

    def _decode_value(self, point: Dict[str, Any], raw_bytes: bytes, *, simulated: bool = False) -> Any:
        datatype = point["datatype"]
        if datatype == "bool":
            bit = point.get("bit")
            if bit is None:
                return bool(raw_bytes[0])
            if len(raw_bytes) >= 2:
                word_value = int.from_bytes(raw_bytes[:2], byteorder="big", signed=False)
                return bool((word_value >> bit) & 0x01)
            return bool(raw_bytes[0] & 0x01)
        if datatype == "bytes":
            return list(raw_bytes[: point["count"]])
        if datatype == "uint16":
            value = int.from_bytes(raw_bytes[:2], byteorder=point["byte_order"], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int16":
            value = int.from_bytes(raw_bytes[:2], byteorder=point["byte_order"], signed=True)
            return self._apply_scale(value, point)
        if datatype == "uint32":
            value = int.from_bytes(raw_bytes[:4], byteorder=point["byte_order"], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int32":
            value = int.from_bytes(raw_bytes[:4], byteorder=point["byte_order"], signed=True)
            return self._apply_scale(value, point)
        if datatype == "float32":
            payload = raw_bytes[:4] if point["byte_order"] == "big" else bytes(reversed(raw_bytes[:4]))
            value = struct.unpack(">f", payload)[0]
            return self._apply_scale(value, point)
        if datatype == "string":
            byte_count = point["count"]
            text = raw_bytes[:byte_count].decode(point["string_encoding"], errors="replace")
            return text.rstrip("\x00 ") if point.get("string_strip", True) else text
        raise ConfigError(f"Unsupported datatype: {datatype}")

    def _apply_scale(self, value: Any, point: Dict[str, Any]) -> Any:
        if isinstance(value, bool):
            return value
        scaled = (value * point.get("scale", 1.0)) + point.get("offset", 0.0)
        if isinstance(value, int) and point.get("scale", 1.0) == 1.0 and point.get("offset", 0.0) == 0.0:
            return int(scaled)
        return scaled

    def _dry_run_record(self, point: Dict[str, Any]) -> Dict[str, Any]:
        datatype = point["datatype"]
        if datatype == "bool":
            value = True
        elif datatype in {"uint16", "uint32"}:
            value = 123
        elif datatype in {"int16", "int32"}:
            value = -123
        elif datatype == "float32":
            value = 12.34
        elif datatype == "bytes":
            value = [1, 2, 3][: point["count"]]
        elif datatype == "string":
            value = f"SIM_{point['name'][:12]}"
        else:
            value = None
        record = {
            "name": point["name"],
            "address": point["address"],
            "area": point["area"],
            "bank": point["bank"],
            "word": point["word"],
            "bit": point["bit"],
            "datatype": datatype,
            "value": value,
            "decoded": value,
            "raw": [],
            "quality": "simulated",
            "domain": point["domain"],
        }
        if point.get("engineering_unit"):
            record["engineering_unit"] = point["engineering_unit"]
        return record

    def _dry_run_block(self, group: Dict[str, Any]) -> bytes:
        size = max(group["word_count"], 1) * 2
        return bytes(((group["word_start"] * 3 + idx) % 256 for idx in range(size)))

    def _load_fins_modules(self) -> Dict[str, Any]:
        if self._modules:
            return self._modules
        try:
            fins_module = importlib.import_module("fins")
            udp_module = importlib.import_module("fins.udp")
        except ImportError as exc:
            raise PermanentConnectionError(
                "The Python 'fins' package is required for live Omron FINS connectivity; install requirements/ot.txt",
                details={"dependency": "fins"},
            ) from exc
        tcp_module = None
        try:
            tcp_module = importlib.import_module("fins.tcp")
        except ImportError:
            tcp_module = None
        self._modules = {"fins": fins_module, "udp": udp_module, "tcp": tcp_module}
        return self._modules

    def _build_client(self, modules: Dict[str, Any]):
        transport = self.config["transport"]
        if transport == "udp":
            factory = getattr(modules["udp"], "UDPFinsConnection", None)
            if factory is None:
                raise PermanentConnectionError("fins.udp.UDPFinsConnection is not available", details={"transport": "udp"})
            return factory()
        if transport == "tcp":
            tcp_module = modules.get("tcp")
            if tcp_module is None:
                raise PermanentConnectionError("Installed fins package does not expose TCP support", details={"transport": "tcp"})
            factory = getattr(tcp_module, "TCPFinsConnection", None)
            if factory is None:
                raise PermanentConnectionError("fins.tcp.TCPFinsConnection is not available", details={"transport": "tcp"})
            return factory()
        raise ConfigError("Unsupported transport")

    def _connect_client(self, client: Any) -> None:
        host = self.config["host"]
        port = self.config["port"]
        timeout_value = self.config["timeout_seconds"]
        if hasattr(client, "set_timeout"):
            try:
                client.set_timeout(timeout_value)
            except Exception:
                pass
        if hasattr(client, "timeout"):
            try:
                client.timeout = timeout_value
            except Exception:
                pass
        transport = self.config["transport"]
        if transport == "udp":
            result = client.connect(host)
        else:
            try:
                result = client.connect(host, port)
            except TypeError:
                result = client.connect(host)
        if result is False:
            raise TransientConnectionError("FINS connect returned False")

    def _apply_node_configuration(self, client: Any) -> None:
        assignments = {
            "dest_net_add": self.config["destination_network"],
            "dest_node_add": self.config["destination_node"],
            "dest_unit_add": self.config["destination_unit"],
            "srce_net_add": self.config["source_network"],
            "srce_node_add": self.config["source_node"],
            "srce_unit_add": self.config["source_unit"],
            "icf": self.config["icf"],
            "gct": self.config["gct"],
            "sid": self.config["service_id"],
        }
        for attr, value in assignments.items():
            if hasattr(client, attr):
                try:
                    setattr(client, attr, value)
                except Exception:
                    pass

    def _extract_response_payload(self, response: Any) -> bytes:
        if isinstance(response, bytes):
            if len(response) >= 14:
                end_code = int.from_bytes(response[12:14], byteorder="big", signed=False)
                if end_code != 0:
                    raise ReadError("FINS read returned non-zero end code", details={"end_code": end_code})
                return response[14:]
            return response
        if isinstance(response, bytearray):
            return self._extract_response_payload(bytes(response))
        if isinstance(response, list):
            return bytes(response)
        payload = getattr(response, "data", None)
        if payload is not None:
            return self._extract_response_payload(payload)
        payload = getattr(response, "payload", None)
        if payload is not None:
            return self._extract_response_payload(payload)
        raise ReadError("Unsupported FINS response payload type", details={"response_type": response.__class__.__name__})

    def _memory_area_code(self, area: str, bank: int = 0) -> int:
        fins_module = self._modules.get("fins")
        areas_obj = None
        if fins_module is not None:
            cls = getattr(fins_module, "FinsPLCMemoryAreas", None)
            if cls is not None:
                try:
                    areas_obj = cls()
                except Exception:
                    areas_obj = None
        if areas_obj is not None:
            candidates = {
                "dm": ["DATA_MEMORY_WORD", "DM_WORD"],
                "cio": ["CIO_WORD"],
                "work": ["WORK_WORD", "WR_WORD"],
                "holding": ["HOLDING_WORD", "HR_WORD"],
                "auxiliary": ["AUXILIARY_WORD", "AR_WORD"],
                "timer": ["TIMER_FLAG", "TIMER_WORD"],
                "counter": ["COUNTER_FLAG", "COUNTER_WORD"],
            }.get(area, [])
            if area == "em":
                candidates = [f"EM{bank}_WORD", f"EM_{bank}_WORD", "EM_WORD"]
            for candidate in candidates:
                if hasattr(areas_obj, candidate):
                    return int(getattr(areas_obj, candidate))
        if area == "em":
            return 0xA0 + bank
        fallback = AREA_FALLBACK_CODES.get(area)
        if fallback is None:
            raise ConfigError(f"Unsupported memory area: {area}")
        return fallback

    def _address_bytes(self, word: int, bit: Optional[int]) -> bytes:
        return bytes([(word >> 8) & 0xFF, word & 0xFF, 0 if bit is None else bit & 0xFF])

    def _payload_bytes_for_point(self, point: Dict[str, Any]) -> int:
        datatype = point["datatype"]
        if datatype == "bool":
            return 1
        if datatype == "bytes":
            return point["count"]
        if datatype == "string":
            return point["count"]
        if datatype in WORD_DATATYPES:
            return WORD_DATATYPES[datatype] * 2
        raise ConfigError(f"Unsupported datatype: {datatype}")

    def _datatype_words(self, datatype: str) -> int:
        if datatype in WORD_DATATYPES:
            return WORD_DATATYPES[datatype]
        if datatype in BIT_DATATYPES:
            return BIT_DATATYPES[datatype]
        raise ConfigError(f"datatype {datatype} requires explicit count")

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise TransientConnectionError("Connector is not connected")

    def _reconnect(self) -> None:
        if not self.config:
            raise TransientConnectionError("No saved Omron FINS configuration available for reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        self.disconnect()
        if not self.connect(reconnect_config):
            message = (self._last_connect_error or {}).get("message", "Reconnection to Omron FINS failed")
            details = (self._last_connect_error or {}).get("details", {})
            raise TransientConnectionError(message, details=details)

    def _safe_identity(self) -> Dict[str, Any]:
        return {
            "transport": self.config.get("transport"),
            "destination": {
                "network": self.config.get("destination_network"),
                "node": self.config.get("destination_node"),
                "unit": self.config.get("destination_unit"),
            },
            "source": {
                "network": self.config.get("source_network"),
                "node": self.config.get("source_node"),
                "unit": self.config.get("source_unit"),
            },
        }

    def _normalize_transport(self, value: Any) -> str:
        normalized = TRANSPORT_ALIASES.get(str(value or "udp").strip().lower())
        if not normalized:
            raise ConfigError("transport must be one of: udp, tcp")
        return normalized

    def _normalize_area(self, value: Any) -> str:
        normalized = AREA_ALIASES.get(str(value or "").strip().lower())
        if not normalized:
            raise ConfigError("area must be one of: cio, work, holding, auxiliary, dm, em, timer, counter")
        return normalized

    def _normalize_datatype(self, value: Any) -> str:
        normalized = DATATYPE_ALIASES.get(str(value or "").strip().lower())
        if not normalized:
            raise ConfigError("Unsupported datatype")
        return normalized

    def _normalize_domain(self, value: Any) -> str:
        domain = str(value or "raw").strip().lower()
        if domain not in DOMAIN_VALUES:
            raise ConfigError("domain must be one of: raw, production, maintenance, energy, quality")
        return domain

    def _normalize_string_encoding(self, value: Any) -> str:
        raw = str(value or "ascii").strip().lower()
        if raw not in {"ascii", "utf-8", "latin-1"}:
            raise ConfigError("string_encoding must be one of: ascii, utf-8, latin-1")
        return raw

    def _normalize_byte_order(self, value: Any) -> str:
        normalized = BYTE_ORDER_ALIASES.get(None if value is None else str(value).strip().lower())
        if not normalized:
            raise ConfigError("byte_order must be one of: big, little")
        return normalized

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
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

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None, maximum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and parsed > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return parsed

    def _error_payload(self, exc: Exception, *, default_code: str) -> Dict[str, Any]:
        code = getattr(exc, "code", default_code)
        message = str(exc) or exc.__class__.__name__
        details = getattr(exc, "details", None) or {"exception_type": exc.__class__.__name__}
        lowered = message.lower()
        if "timed out" in lowered or "timeout" in lowered:
            code = "timeout"
        elif isinstance(exc, ConfigError):
            code = "config_error"
        elif isinstance(exc, PermanentConnectionError):
            code = exc.code
        elif isinstance(exc, TransientConnectionError):
            code = exc.code
        elif isinstance(exc, ReadError):
            code = exc.code
        elif "not connected" in lowered:
            code = "not_connected"
        elif "required" in lowered and "fins" in lowered:
            code = "dependency_missing"
        return {"code": code, "message": message, "details": details}

    def _sanitize_payload(self, payload: Any) -> Any:
        if isinstance(payload, dict):
            sanitized: Dict[str, Any] = {}
            for key, value in payload.items():
                if str(key).lower() in {"password", "token", "secret"}:
                    sanitized[key] = "***" if value not in (None, "") else value
                else:
                    sanitized[key] = self._sanitize_payload(value)
            return sanitized
        if isinstance(payload, list):
            return [self._sanitize_payload(item) for item in payload]
        return payload

from __future__ import annotations

import importlib
import json
import struct
import time
from typing import Any, Dict, List, Optional, Tuple

from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception


AREA_ALIASES = {
    "db": "db",
    "data_block": "db",
    "data blocks": "db",
    "i": "input",
    "e": "input",
    "input": "input",
    "inputs": "input",
    "q": "output",
    "a": "output",
    "output": "output",
    "outputs": "output",
    "m": "memory",
    "memory": "memory",
    "merker": "memory",
    "mk": "memory",
    "t": "timer",
    "timer": "timer",
    "timers": "timer",
    "c": "counter",
    "counter": "counter",
    "counters": "counter",
}

AREA_CODES = {
    "input": 0x81,
    "output": 0x82,
    "memory": 0x83,
    "db": 0x84,
    "counter": 0x1C,
    "timer": 0x1D,
}

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}

DATATYPE_SIZES = {
    "bool": 1,
    "byte": 1,
    "uint8": 1,
    "int8": 1,
    "char": 1,
    "uint16": 2,
    "int16": 2,
    "word": 2,
    "uint32": 4,
    "int32": 4,
    "dword": 4,
    "float32": 4,
    "real": 4,
    "uint64": 8,
    "int64": 8,
    "float64": 8,
    "lreal": 8,
}

DATATYPE_ALIASES = {
    "bool": "bool",
    "bit": "bool",
    "byte": "byte",
    "uint8": "uint8",
    "usint": "uint8",
    "int8": "int8",
    "sint": "int8",
    "char": "char",
    "uint16": "uint16",
    "word": "uint16",
    "int16": "int16",
    "int": "int16",
    "uint32": "uint32",
    "dword": "uint32",
    "int32": "int32",
    "dint": "int32",
    "float32": "float32",
    "real": "float32",
    "uint64": "uint64",
    "int64": "int64",
    "lint": "int64",
    "float64": "float64",
    "lreal": "float64",
    "string": "string",
    "bytes": "bytes",
    "raw": "bytes",
}

ADDRESS_PREFIX_DEFAULTS = {
    "x": "bool",
    "b": "uint8",
    "w": "uint16",
    "d": "uint32",
}


class SiemensS7Connector(BaseConnector):
    connector_id = "siemens_s7"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 10
    max_retries = 2

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.snap7_module = None
        self._last_connect_error: Dict[str, Any] | None = None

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
                source_type="plc",
                vendor=str(self.config.get("vendor") or "siemens"),
                extra={
                    "port": self.config["port"],
                    "rack": self.config["rack"],
                    "slot": self.config["slot"],
                    "connection_type": self.config["connection_type"],
                },
            )

            if self.config["dry_run"]:
                self.connected = True
                self.client = {"mode": "dry_run", "host": self.config["host"]}
                log_event("info", "siemens_s7.connect.dry_run", connector=self.connector_id, source=source)
                return True

            snap7 = self._load_snap7()
            client = self._build_client(snap7)

            def _do_connect():
                result = client.connect(self.config["host"], self.config["rack"], self.config["slot"], self.config["port"])
                if result is False:
                    raise TransientConnectionError("snap7 connect returned False")
                return True

            (_result, meta) = self.with_retry(_do_connect)
            self.client = client
            self.connected = bool(self._is_client_connected(client))
            if not self.connected:
                raise TransientConnectionError("snap7 client reports disconnected state after connect")
            log_event(
                "info",
                "siemens_s7.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="connect_failed")
            self._last_connect_error = error_payload
            log_event("error", "siemens_s7.connect.failed", connector=self.connector_id, error=error_payload, config=self._sanitize_payload(config))
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        client = self.client
        if client and hasattr(client, "disconnect"):
            try:
                client.disconnect()
            except Exception:
                pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="siemens")
        try:
            effective_query = self._apply_profile(query)
            normalized = self._validate_query(effective_query)
            if normalized["mode"] == "points":
                payload = self._read_points(normalized, source, dry_run=normalized["dry_run"])
            else:
                payload = self._read_single(normalized, source, dry_run=normalized["dry_run"])
            payload["elapsed_seconds"] = round(float(time.time() - start), 3)
            log_event(
                "info",
                "siemens_s7.read.ok",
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
                "siemens_s7.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_payload(query),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="siemens")
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config.get("host"),
                        "rack": self.config.get("rack"),
                        "slot": self.config.get("slot"),
                        "port": self.config.get("port"),
                    }],
                    {
                        "mode": "dry_run",
                        "library": "python-snap7",
                        "profiles": sorted(self.config.get("profiles", {}).keys()),
                        "address_formats": self._supported_address_formats(),
                        "session": self._session_summary(),
                    },
                    time.time() - start,
                )

            if not self.connected or not self.client:
                error_payload = self._last_connect_error or {"code": "connect_failed", "message": "Connection test failed", "details": {}}
                return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

            cpu_info = self._safe_client_info("get_cpu_info")
            cp_info = self._safe_client_info("get_cp_info")
            order_code = self._safe_client_info("get_order_code")
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self.config.get("host"),
                    "rack": self.config.get("rack"),
                    "slot": self.config.get("slot"),
                    "port": self.config.get("port"),
                    "connected": bool(self._is_client_connected(self.client)),
                }],
                {
                    "mode": "live",
                    "library": "python-snap7",
                    "cpu_info": cpu_info,
                    "cp_info": cp_info,
                    "order_code": order_code,
                    "profiles": sorted(self.config.get("profiles", {}).keys()),
                    "session": self._session_summary(),
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="connect_failed")
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="plc", vendor="siemens")
        items: List[dict] = [
            {
                "type": "support_scope",
                "source": source,
                "library": "python-snap7",
                "transport": "S7comm over ISO-on-TCP",
                "supported_series": ["S7-300", "S7-400", "S7-1200", "S7-1500"],
                "requires": [
                    "reachable TCP/102",
                    "correct rack/slot",
                    "known areas/DBs/offsets",
                    "PLC-side permissions compatible with S7 client access",
                ],
            },
            {
                "type": "address_formats",
                "items": self._supported_address_formats(),
            },
            {
                "type": "session_semantics",
                "transport": "s7comm_iso_on_tcp",
                "defaults": {"port": 102, "rack": 0, "slot": 1, "connection_type": 3},
                "read_semantics": [
                    "Single reads return per-point decoded values plus raw bytes.",
                    "Points mode coalesces contiguous reads by area/db_number/start to reduce round-trips.",
                    "Addressing is absolute-memory oriented; symbolic browse is intentionally out of scope.",
                ],
            },
            {
                "type": "profiles",
                "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
                "note": "Profiles are named point lists. They help organize known tags but do not infer PLC tags automatically.",
            },
            {
                "type": "limitations",
                "items": [
                    "This connector reads known addresses; it does not browse symbolic tags from a PLC engineering project.",
                    "S7-1200/1500 often require compatible access settings such as GET/PUT or equivalent partner access allowance.",
                    "Optimized DBs and symbolic-only addressing are not reliably discoverable through generic S7 raw memory access.",
                    "Real discovery still depends on TIA Portal knowledge, exported tag lists, or vendor documentation.",
                ],
            },
        ]
        if self.connected and self.client and not self.config.get("dry_run"):
            items.insert(1, {
                "type": "identity",
                "cpu_info": self._safe_client_info("get_cpu_info"),
                "cp_info": self._safe_client_info("get_cp_info"),
                "order_code": self._safe_client_info("get_order_code"),
            })
        return items

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        self.require(config, ["host"])
        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("host must not be empty")

        port = self._coerce_int(config.get("port", config.get("tcp_port", 102)), field="port", minimum=1, maximum=65535)
        rack = self._coerce_int(config.get("rack", 0), field="rack", minimum=0, maximum=255)
        slot = self._coerce_int(config.get("slot", 1), field="slot", minimum=0, maximum=255)
        timeout_seconds = self._coerce_float(config.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1, maximum=120.0)
        max_retries = self._coerce_int(config.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        connection_type = self._coerce_int(config.get("connection_type", 3), field="connection_type", minimum=1, maximum=255)
        pdu_length = self._coerce_int(config.get("pdu_length", 480), field="pdu_length", minimum=240, maximum=960)
        profiles = self._validate_profiles(config.get("profiles"))

        return {
            **dict(config),
            "host": host,
            "port": port,
            "rack": rack,
            "slot": slot,
            "timeout_seconds": timeout_seconds,
            "max_retries": max_retries,
            "connection_type": connection_type,
            "pdu_length": pdu_length,
            "vendor": str(config.get("vendor") or "siemens"),
            "source_type": str(config.get("source_type") or "plc"),
            "dry_run": self._coerce_bool(config.get("dry_run", False), field="dry_run"),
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
                "domain": self._normalize_domain(profile.get("domain", "raw")),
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
            return {"mode": "points", "points": normalized_points, "dry_run": dry_run, "profile": query.get("profile"), "domain": domain}
        if dry_run and query.get("address") in (None, "") and query.get("area") in (None, ""):
            query = {**query, "address": "DB1.DBB0", "datatype": query.get("datatype", "bytes"), "count": query.get("count", 4)}
        point = self._normalize_point(query, index=0, inherited_domain=self._normalize_domain(query.get("domain", "raw")))
        return {"mode": "single", "point": point, "dry_run": dry_run, "domain": point["domain"], "profile": query.get("profile")}

    def _normalize_point(self, point: Dict[str, Any], *, index: int, inherited_domain: str) -> Dict[str, Any]:
        if not isinstance(point, dict):
            raise ConfigError(f"point at index {index} must be an object")
        if point.get("address") not in (None, ""):
            normalized = self._parse_address(str(point["address"]))
        else:
            normalized = self._parse_explicit_address(point)

        datatype = self._normalize_datatype(point.get("datatype", normalized.get("datatype")))
        string_format = self._normalize_string_format(point.get("string_format", "plain"))
        string_encoding = self._normalize_string_encoding(point.get("string_encoding", "latin-1"))

        if datatype in {"string", "bytes"}:
            declared_count = point.get("count", point.get("size"))
            if declared_count in (None, ""):
                raise ConfigError(f"point at index {index} requires count/size for datatype {datatype}")
            declared_count = self._coerce_int(declared_count, field="count", minimum=1, maximum=2048)
            read_size = declared_count + 2 if datatype == "string" and string_format == "s7" else declared_count
        else:
            read_size = DATATYPE_SIZES[datatype]
            if point.get("count") not in (None, "") and self._coerce_int(point.get("count"), field="count", minimum=1) != read_size:
                raise ConfigError(f"datatype {datatype} requires count={read_size}")
            declared_count = read_size

        if normalized["area"] in {"timer", "counter"} and normalized["db_number"] != 0:
            raise ConfigError("timer/counter areas cannot use db_number")
        if normalized["area"] != "db" and normalized["db_number"] != 0:
            raise ConfigError("db_number is only valid for DB area")
        if normalized["bit"] is not None and datatype != "bool":
            raise ConfigError("bit addressing is only valid for datatype bool")

        name = str(point.get("name") or normalized.get("address") or f"point_{index}")
        domain = self._normalize_domain(point.get("domain", inherited_domain))
        scale = self._coerce_float(point.get("scale", 1.0), field="scale")
        offset = self._coerce_float(point.get("offset", 0.0), field="offset")

        return {
            "name": name,
            "address": normalized["address"],
            "area": normalized["area"],
            "area_code": AREA_CODES[normalized["area"]],
            "db_number": normalized["db_number"],
            "start": normalized["start"],
            "bit": normalized["bit"],
            "datatype": datatype,
            "count": declared_count,
            "read_size": read_size,
            "domain": domain,
            "scale": scale,
            "offset": offset,
            "string_encoding": string_encoding,
            "string_format": string_format,
            "engineering_unit": None if point.get("engineering_unit") in (None, "") else str(point.get("engineering_unit")),
            "byte_order": self._normalize_byte_order(point.get("byte_order", "big")),
            "point_index": index,
        }

    def _parse_explicit_address(self, point: Dict[str, Any]) -> Dict[str, Any]:
        area = self._normalize_area(point.get("area"))
        if area == "db":
            db_number = self._coerce_int(point.get("db_number"), field="db_number", minimum=1, maximum=65535)
        else:
            db_number = 0
        start = self._coerce_int(point.get("start", 0), field="start", minimum=0, maximum=16777215)
        bit_value = point.get("bit")
        bit = None if bit_value in (None, "") else self._coerce_int(bit_value, field="bit", minimum=0, maximum=7)
        inferred_datatype = "bool" if bit is not None else "bytes"
        address = self._format_explicit_address(area, db_number, start, bit)
        return {
            "address": address,
            "area": area,
            "db_number": db_number,
            "start": start,
            "bit": bit,
            "datatype": inferred_datatype,
        }

    def _parse_address(self, raw_address: str) -> Dict[str, Any]:
        address = raw_address.strip().upper()
        if not address:
            raise ConfigError("address must not be empty")

        if address.startswith("DB"):
            return self._parse_db_address(address)
        if address[0] in {"I", "E", "Q", "A", "M", "T", "C"}:
            return self._parse_non_db_address(address)
        raise ConfigError(f"Unsupported S7 address format: {raw_address}")

    def _parse_db_address(self, address: str) -> Dict[str, Any]:
        if "." not in address:
            raise ConfigError("DB address must include a selector like DB1.DBX0.0 or DB1.DBD4")
        db_part, selector = address.split(".", 1)
        db_number = self._coerce_int(db_part[2:], field="db_number", minimum=1, maximum=65535)
        selector = selector.upper()
        if selector.startswith("DBX"):
            byte_part, bit_part = selector[3:].split(".", 1) if "." in selector[3:] else (selector[3:], None)
            if bit_part is None:
                raise ConfigError("DBX address requires bit position, e.g. DB1.DBX0.0")
            start = self._coerce_int(byte_part, field="start", minimum=0, maximum=16777215)
            bit = self._coerce_int(bit_part, field="bit", minimum=0, maximum=7)
            datatype = "bool"
        elif selector.startswith("DBB"):
            start = self._coerce_int(selector[3:], field="start", minimum=0, maximum=16777215)
            bit = None
            datatype = "uint8"
        elif selector.startswith("DBW"):
            start = self._coerce_int(selector[3:], field="start", minimum=0, maximum=16777215)
            bit = None
            datatype = "uint16"
        elif selector.startswith("DBD"):
            start = self._coerce_int(selector[3:], field="start", minimum=0, maximum=16777215)
            bit = None
            datatype = "uint32"
        else:
            raise ConfigError(f"Unsupported DB selector in address: {address}")
        return {"address": address, "area": "db", "db_number": db_number, "start": start, "bit": bit, "datatype": datatype}

    def _parse_non_db_address(self, address: str) -> Dict[str, Any]:
        area_letter = address[0]
        rest = address[1:]
        area = {
            "I": "input",
            "E": "input",
            "Q": "output",
            "A": "output",
            "M": "memory",
            "T": "timer",
            "C": "counter",
        }[area_letter]

        if area in {"timer", "counter"}:
            start = self._coerce_int(rest, field="start", minimum=0, maximum=65535)
            return {"address": address, "area": area, "db_number": 0, "start": start, "bit": None, "datatype": "uint16"}

        if "." in rest and rest.split(".", 1)[0].isdigit() and rest.split(".", 1)[1].isdigit():
            byte_part, bit_part = rest.split(".", 1)
            start = self._coerce_int(byte_part, field="start", minimum=0, maximum=16777215)
            bit = self._coerce_int(bit_part, field="bit", minimum=0, maximum=7)
            return {"address": address, "area": area, "db_number": 0, "start": start, "bit": bit, "datatype": "bool"}

        if not rest:
            raise ConfigError(f"Invalid S7 address: {address}")
        prefix = rest[0]
        offset_text = rest[1:] if prefix.isalpha() else rest
        datatype = ADDRESS_PREFIX_DEFAULTS.get(prefix.lower(), "uint8" if prefix.isdigit() else None)
        if datatype is None:
            raise ConfigError(f"Unsupported S7 address selector in {address}")
        start = self._coerce_int(offset_text, field="start", minimum=0, maximum=16777215)
        return {"address": address, "area": area, "db_number": 0, "start": start, "bit": None, "datatype": datatype}

    def _format_explicit_address(self, area: str, db_number: int, start: int, bit: Optional[int]) -> str:
        if area == "db":
            if bit is not None:
                return f"DB{db_number}.DBX{start}.{bit}"
            return f"DB{db_number}.DBB{start}"
        letter = {"input": "I", "output": "Q", "memory": "M", "timer": "T", "counter": "C"}[area]
        if bit is not None:
            return f"{letter}{start}.{bit}"
        return f"{letter}B{start}" if area in {"input", "output", "memory"} else f"{letter}{start}"

    def _read_single(self, normalized: Dict[str, Any], source: Dict[str, Any], *, dry_run: bool) -> dict:
        point = normalized["point"]
        metadata = {
            "mode": "dry_run" if dry_run else "live",
            "read_mode": "single",
            "profile": normalized.get("profile"),
            "session": self._session_summary(),
            "addressing": self._point_trace(point),
        }
        metadata = {k: v for k, v in metadata.items() if v not in (None, {}, [])}
        if dry_run:
            record = self._dry_run_record(point)
            metadata.update({"address": point["address"], "datatype": point["datatype"], "read_size": point["read_size"]})
            return self.ok(source, point["domain"], [record], metadata)
        raw_bytes, retry_meta = self._read_bytes(point)
        record = self._record_from_point(point, raw_bytes)
        metadata.update({"address": point["address"], "datatype": point["datatype"], "read_size": point["read_size"], **retry_meta})
        return self.ok(source, point["domain"], [record], metadata)

    def _read_points(self, normalized: Dict[str, Any], source: Dict[str, Any], *, dry_run: bool) -> dict:
        records: List[Dict[str, Any]] = []
        grouped = self._group_points(normalized["points"])
        attempts = 0
        retried = False
        for group in grouped:
            if dry_run:
                block = bytes(((group["start"] + idx) % 256 for idx in range(group["size"])))
            else:
                block, retry_meta = self._read_block(group)
                attempts += int(retry_meta.get("attempts", 1))
                retried = retried or bool(retry_meta.get("retried", False))
            for point in group["points"]:
                offset = point["start"] - group["start"]
                raw_bytes = block[offset: offset + point["read_size"]]
                records.append(self._record_from_point(point, raw_bytes, simulated=dry_run))
        domain = records[0]["domain"] if records and all(record["domain"] == records[0]["domain"] for record in records) else "raw"
        metadata = {
            "mode": "dry_run" if dry_run else "live",
            "read_mode": "points",
            "point_count": len(normalized["points"]),
            "grouped_requests": len(grouped),
            "attempts": attempts or 1,
            "retried": retried,
            "profile": normalized.get("profile"),
            "session": self._session_summary(),
            "addressing": {
                "areas": sorted({point["area"] for point in normalized["points"]}),
                "db_numbers": sorted({point["db_number"] for point in normalized["points"] if point["db_number"]}),
                "points": [self._point_trace(point) for point in normalized["points"]],
            },
        }
        metadata = {k: v for k, v in metadata.items() if v not in (None, {}, [])}
        return self.ok(source, domain, records, metadata)

    def _group_points(self, points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sorted_points = sorted(points, key=lambda item: (item["area"], item["db_number"], item["start"], item["read_size"]))
        groups: List[Dict[str, Any]] = []
        for point in sorted_points:
            start = point["start"]
            end = start + point["read_size"]
            if groups:
                current = groups[-1]
                same_space = current["area"] == point["area"] and current["db_number"] == point["db_number"]
                contiguous = start <= current["end"]
                if same_space and contiguous:
                    current["points"].append(point)
                    current["end"] = max(current["end"], end)
                    current["size"] = current["end"] - current["start"]
                    continue
            groups.append({
                "area": point["area"],
                "area_code": point["area_code"],
                "db_number": point["db_number"],
                "start": start,
                "end": end,
                "size": point["read_size"],
                "points": [point],
            })
        return groups

    def _read_block(self, group: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        return self._read_bytes({
            "area": group["area"],
            "area_code": group["area_code"],
            "db_number": group["db_number"],
            "start": group["start"],
            "read_size": group["size"],
            "address": f"{group['area']}:{group['db_number']}:{group['start']}",
        })

    def _read_bytes(self, point: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        self._ensure_connected()

        def _do_read():
            if point["area"] == "db":
                data = self.client.db_read(point["db_number"], point["start"], point["read_size"])
            else:
                data = self.client.read_area(point["area_code"], point["db_number"], point["start"], point["read_size"])
            if data is None:
                raise ReadError("snap7 returned no data")
            return bytes(data)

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
            "db_number": point["db_number"],
            "start": point["start"],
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
            record["string_format"] = point["string_format"]
            record["string_encoding"] = point["string_encoding"]
        return record

    def _decode_value(self, point: Dict[str, Any], raw_bytes: bytes, *, simulated: bool = False) -> Any:
        datatype = point["datatype"]
        if len(raw_bytes) < point["read_size"]:
            raise ReadError(f"Response shorter than expected for {point['address']}: expected {point['read_size']} bytes, got {len(raw_bytes)}")

        if datatype == "bool":
            bit = point.get("bit")
            if bit is None:
                raise ConfigError("bool decoding requires bit position")
            return bool((raw_bytes[0] >> bit) & 0x01)
        if datatype in {"bytes", "byte", "uint8"}:
            return raw_bytes[0] if datatype != "bytes" else list(raw_bytes)
        if datatype == "int8":
            return struct.unpack(">b", raw_bytes[:1])[0]
        if datatype == "char":
            return raw_bytes[:1].decode(point.get("string_encoding", "latin-1"), errors="replace")
        if datatype in {"uint16", "word"}:
            value = int.from_bytes(raw_bytes[:2], byteorder=point["byte_order"], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int16":
            value = int.from_bytes(raw_bytes[:2], byteorder=point["byte_order"], signed=True)
            return self._apply_scale(value, point)
        if datatype in {"uint32", "dword"}:
            value = int.from_bytes(raw_bytes[:4], byteorder=point["byte_order"], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int32":
            value = int.from_bytes(raw_bytes[:4], byteorder=point["byte_order"], signed=True)
            return self._apply_scale(value, point)
        if datatype in {"float32", "real"}:
            payload = raw_bytes[:4] if point["byte_order"] == "big" else bytes(reversed(raw_bytes[:4]))
            value = struct.unpack(">f", payload)[0]
            return self._apply_scale(value, point)
        if datatype == "uint64":
            value = int.from_bytes(raw_bytes[:8], byteorder=point["byte_order"], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int64":
            value = int.from_bytes(raw_bytes[:8], byteorder=point["byte_order"], signed=True)
            return self._apply_scale(value, point)
        if datatype in {"float64", "lreal"}:
            payload = raw_bytes[:8] if point["byte_order"] == "big" else bytes(reversed(raw_bytes[:8]))
            value = struct.unpack(">d", payload)[0]
            return self._apply_scale(value, point)
        if datatype == "string":
            if point["string_format"] == "s7":
                max_length = raw_bytes[0]
                current_length = raw_bytes[1]
                if current_length > max_length:
                    raise ReadError(f"Invalid S7 string header for {point['address']}: current length exceeds max length")
                text_bytes = raw_bytes[2: 2 + current_length]
            else:
                text_bytes = raw_bytes[: point["count"]]
            return text_bytes.decode(point["string_encoding"], errors="replace").rstrip("\x00 ")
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
        elif datatype in {"bytes", "byte", "uint8"}:
            value = [1, 2, 3][: point["count"]] if datatype == "bytes" else 1
        elif datatype == "int8":
            value = -1
        elif datatype == "char":
            value = "A"
        elif datatype in {"uint16", "word", "uint32", "dword", "uint64"}:
            value = 123
        elif datatype in {"int16", "int32", "int64"}:
            value = -123
        elif datatype in {"float32", "real", "float64", "lreal"}:
            value = 12.34
        elif datatype == "string":
            value = f"SIM_{point['name'][:12]}"
        else:
            value = None
        record = {
            "name": point["name"],
            "address": point["address"],
            "area": point["area"],
            "db_number": point["db_number"],
            "start": point["start"],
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


    def _session_summary(self) -> Dict[str, Any]:
        if not self.config:
            return {}
        return {
            "transport": "s7comm_iso_on_tcp",
            "host": self.config.get("host"),
            "port": self.config.get("port"),
            "rack": self.config.get("rack"),
            "slot": self.config.get("slot"),
            "connection_type": self.config.get("connection_type"),
            "pdu_length": self.config.get("pdu_length"),
            "connected": bool(self.connected),
            "dry_run": bool(self.config.get("dry_run")),
        }

    def _point_trace(self, point: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "name": point.get("name"),
            "address": point.get("address"),
            "area": point.get("area"),
            "db_number": point.get("db_number"),
            "start": point.get("start"),
            "bit": point.get("bit"),
            "datatype": point.get("datatype"),
            "read_size": point.get("read_size"),
        }

    def _supported_address_formats(self) -> List[str]:
        return [
            "DB1.DBX0.0   -> DB bit",
            "DB1.DBB2     -> DB byte",
            "DB1.DBW4     -> DB word",
            "DB1.DBD8     -> DB dword/REAL base offset",
            "I0.0 / Q0.0 / M10.1 -> process image or merker bits",
            "IB0 / QB2 / MB4 -> bytes",
            "IW0 / QW2 / MW4 -> words",
            "ID0 / QD4 / MD8 -> dwords/REAL base offsets",
            "T5 / C3 -> timer or counter index",
            "Explicit query form: area=db|input|output|memory|timer|counter with db_number/start/bit",
        ]

    def _load_snap7(self):
        if self.snap7_module is not None:
            return self.snap7_module
        try:
            self.snap7_module = importlib.import_module("snap7")
            return self.snap7_module
        except ImportError as exc:
            raise PermanentConnectionError(
                "python-snap7 is required for live Siemens S7 connectivity; install requirements/ot.txt",
                details={"dependency": "python-snap7"},
            ) from exc

    def _build_client(self, snap7_module):
        client = snap7_module.client.Client()
        if hasattr(client, "set_connection_type"):
            try:
                client.set_connection_type(self.config["connection_type"])
            except Exception:
                pass
        if hasattr(client, "set_param"):
            param_codes = {"pdu_length": 10}
            for name, code in param_codes.items():
                try:
                    client.set_param(code, self.config[name])
                except Exception:
                    pass
        return client

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client or not self._is_client_connected(self.client):
            raise TransientConnectionError("Connector is not connected")

    def _is_client_connected(self, client: Any) -> bool:
        getter = getattr(client, "get_connected", None)
        if callable(getter):
            try:
                return bool(getter())
            except Exception:
                return False
        return bool(client)

    def _reconnect(self) -> None:
        if not self.config:
            raise TransientConnectionError("No saved Siemens S7 configuration available for reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        self.disconnect()
        if not self.connect(reconnect_config):
            message = (self._last_connect_error or {}).get("message", "Reconnection to Siemens S7 failed")
            details = (self._last_connect_error or {}).get("details", {})
            raise TransientConnectionError(message, details=details)

    def _safe_client_info(self, method_name: str) -> Dict[str, Any] | None:
        if not self.client or not hasattr(self.client, method_name):
            return None
        try:
            info = getattr(self.client, method_name)()
        except Exception:
            return None
        return self._object_to_dict(info)

    def _object_to_dict(self, value: Any) -> Dict[str, Any] | None:
        if value in (None, ""):
            return None
        if isinstance(value, dict):
            return {str(k): self._scalarize(v) for k, v in value.items()}
        payload: Dict[str, Any] = {}
        for attr in dir(value):
            if attr.startswith("_"):
                continue
            try:
                item = getattr(value, attr)
            except Exception:
                continue
            if callable(item):
                continue
            payload[attr] = self._scalarize(item)
        return payload or {"value": str(value)}

    def _scalarize(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, bytes):
            return list(value)
        if isinstance(value, (list, tuple)):
            return [self._scalarize(item) for item in value]
        return str(value)

    def _normalize_area(self, value: Any) -> str:
        normalized = AREA_ALIASES.get(str(value or "").strip().lower())
        if not normalized:
            raise ConfigError("area must be one of: db, input, output, memory, timer, counter")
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

    def _normalize_string_format(self, value: Any) -> str:
        raw = str(value or "plain").strip().lower()
        if raw not in {"plain", "s7"}:
            raise ConfigError("string_format must be one of: plain, s7")
        return raw

    def _normalize_string_encoding(self, value: Any) -> str:
        raw = str(value or "latin-1").strip().lower()
        if raw not in {"latin-1", "ascii", "utf-8"}:
            raise ConfigError("string_encoding must be one of: latin-1, ascii, utf-8")
        return raw

    def _normalize_byte_order(self, value: Any) -> str:
        raw = str(value or "big").strip().lower()
        if raw not in {"big", "little"}:
            raise ConfigError("byte_order must be one of: big, little")
        return raw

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
        elif isinstance(exc, DiscoverError):
            code = exc.code
        elif "not connected" in lowered:
            code = "not_connected"
        elif "snap7" in lowered and "required" in lowered:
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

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

FRAME_TYPE_ALIASES = {
    None: "3e",
    "": "3e",
    "3e": "3e",
    "3e_frame": "3e",
    "type3e": "3e",
    "mc3e": "3e",
    "3e_binary": "3e",
    "4e": "4e",
    "4e_frame": "4e",
    "type4e": "4e",
    "mc4e": "4e",
}

COMM_TYPE_ALIASES = {
    None: "binary",
    "": "binary",
    "binary": "binary",
    "bin": "binary",
    "ascii": "ascii",
}

PLC_TYPE_ALIASES = {
    None: "Q",
    "": "Q",
    "q": "Q",
    "qseries": "Q",
    "q_series": "Q",
    "l": "L",
    "lseries": "L",
    "l_series": "L",
    "qna": "QnA",
    "qna_series": "QnA",
    "iq-l": "iQ-L",
    "iql": "iQ-L",
    "iq_l": "iQ-L",
    "iq-r": "iQ-R",
    "iqr": "iQ-R",
    "iq_r": "iQ-R",
}

BYTE_ORDER_ALIASES = {
    None: "little",
    "": "little",
    "little": "little",
    "le": "little",
    "big": "big",
    "be": "big",
}

DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}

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

BIT_DEVICE_PREFIXES = {
    "X", "Y", "M", "L", "F", "V", "B", "SB", "DX", "DY", "SM", "TS", "TC", "CS", "CC"
}
WORD_DEVICE_PREFIXES = {
    "D", "W", "R", "ZR", "SD", "SW", "TN", "CN", "Z"
}
HEX_DEVICE_PREFIXES = {"X", "Y", "B", "W", "SB", "SW", "DX", "DY"}
PREFIX_ORDER = sorted(BIT_DEVICE_PREFIXES | WORD_DEVICE_PREFIXES, key=len, reverse=True)


class MitsubishiMelsecConnector(BaseConnector):
    connector_id = "mitsubishi_melsec"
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
                    "frame_type": self.config["frame_type"],
                    "plctype": self.config["plctype"],
                    "commtype": self.config["commtype"],
                    "network": self.config["network"],
                    "pc": self.config["pc"],
                    "dest_moduleio": self.config["dest_moduleio"],
                    "dest_modulesta": self.config["dest_modulesta"],
                },
            )

            if self.config["dry_run"]:
                self.client = {
                    "mode": "dry_run",
                    "frame_type": self.config["frame_type"],
                    "plctype": self.config["plctype"],
                    "commtype": self.config["commtype"],
                }
                self.connected = True
                log_event("info", "mitsubishi_melsec.connect.dry_run", connector=self.connector_id, source=source)
                return True

            pymcprotocol = self._load_pymcprotocol()
            client = self._build_client(pymcprotocol)
            self._apply_access_options(client)

            def _do_connect():
                self._connect_client(client)
                return True

            (_result, meta) = self.with_retry(_do_connect)
            self.client = client
            self.connected = True
            log_event(
                "info",
                "mitsubishi_melsec.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="connect_failed")
            self._last_connect_error = error_payload
            log_event(
                "error",
                "mitsubishi_melsec.connect.failed",
                connector=self.connector_id,
                error=error_payload,
                config=self._sanitize_payload(config),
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
        source = self._last_source or self.source(source_type="plc", vendor="mitsubishi")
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
                "mitsubishi_melsec.read.ok",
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
                "mitsubishi_melsec.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_payload(query),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="mitsubishi")
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config.get("host"),
                        "port": self.config.get("port"),
                        "frame_type": self.config.get("frame_type"),
                        "plctype": self.config.get("plctype"),
                        "commtype": self.config.get("commtype"),
                    }],
                    {
                        "mode": "dry_run",
                        "library": "pymcprotocol",
                        "profiles": sorted(self.config.get("profiles", {}).keys()),
                        "session": self._session_summary(),
                    },
                    time.time() - start,
                )

            if not self.connected or not self.client:
                error_payload = self._last_connect_error or {"code": "connect_failed", "message": "Connection test failed", "details": {}}
                return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

            identity = self._safe_identity()
            cpu_info = self._safe_cpu_info()
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self.config.get("host"),
                    "port": self.config.get("port"),
                    "frame_type": self.config.get("frame_type"),
                    "plctype": self.config.get("plctype"),
                    "connected": True,
                }],
                {
                    "mode": "live",
                    "library": "pymcprotocol",
                    "profiles": sorted(self.config.get("profiles", {}).keys()),
                    "identity": identity,
                    "cpu_info": cpu_info,
                    "session": self._session_summary(),
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc, default_code="connect_failed")
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="plc", vendor="mitsubishi")
        cpu_info = self._safe_cpu_info() if self.connected and self.client and not self.config.get("dry_run") else {}
        items = [
            {
                "type": "support_scope",
                "source": source,
                "library": "pymcprotocol",
                "protocol": "Mitsubishi MC Protocol",
                "frames": ["3E", "4E"],
                "supported_operations": ["connect", "test", "read", "discover"],
            },
            {
                "type": "addressing",
                "supported_device_prefixes": sorted(WORD_DEVICE_PREFIXES | BIT_DEVICE_PREFIXES),
                "examples": [
                    "D100",
                    "D100.3",
                    "ZR1000",
                    "W100",
                    "M100",
                    "X0x1A",
                    "Y0x20",
                    "R500",
                    "Explicit query: device=D|ZR|M|X|Y etc. with number and optional bit",
                ],
            },
            {
                "type": "datatypes",
                "supported": ["bool", "uint16", "int16", "uint32", "int32", "float32", "string", "bytes"],
                "notes": [
                    "Bit devices (M/X/Y/B/L/F/etc.) are exposed as bool reads.",
                    "Word devices (D/W/R/ZR/SD/etc.) support typed word-based decode.",
                    "string and bytes require explicit count/size.",
                    "Word-bit addressing like D100.3 is supported via read-and-mask of the parent word.",
                ],
            },
            {
                "type": "session_semantics",
                "transport": "mitsubishi_mc_protocol_tcp",
                "defaults": {"port": 1025, "frame_type": "3e", "commtype": "binary", "plctype": "Q"},
                "read_semantics": [
                    "Single reads preserve the requested device/datatype in metadata.",
                    "Points mode coalesces contiguous reads by device family/prefix for fewer MC requests.",
                    "Addressing is device-memory oriented; semantic tag browse is intentionally out of scope.",
                ],
            },
            {
                "type": "profiles",
                "available_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
                "note": "Profiles are validated named point lists for known MELSEC memory maps.",
            },
            {
                "type": "limitations",
                "items": [
                    "This connector targets MC Protocol Ethernet access using practical read surfaces rather than GX Works project import or symbolic browse.",
                    "pymcprotocol documents tested support primarily for 3E and notes 4E is implemented but not tested upstream.",
                    "Automatic discovery of semantic plant tags is not generally available over raw MC Protocol without an external map.",
                    "Write operations are intentionally not implemented in this connector.",
                    "Live validation still requires a reachable Mitsubishi PLC, enabled MC Protocol port, correct network/station settings and real device addresses.",
                ],
            },
        ]
        if cpu_info:
            items.append({"type": "cpu_info", **cpu_info})
        return items

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        self.require(config, ["host"])
        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("host must not be empty")

        frame_type = self._normalize_frame_type(config.get("frame_type", "3e"))
        commtype = self._normalize_commtype(config.get("commtype", "binary"))
        plctype = self._normalize_plctype(config.get("plctype", "Q"))
        port = self._coerce_int(config.get("port", 1025), field="port", minimum=1, maximum=65535)
        timeout_seconds = self._coerce_float(config.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1, maximum=120.0)
        max_retries = self._coerce_int(config.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        network = self._coerce_int(config.get("network", 0), field="network", minimum=0, maximum=255)
        pc = self._coerce_int(config.get("pc", 255), field="pc", minimum=0, maximum=255)
        dest_moduleio = self._coerce_int(config.get("dest_moduleio", 1023), field="dest_moduleio", minimum=0, maximum=65535)
        dest_modulesta = self._coerce_int(config.get("dest_modulesta", 0), field="dest_modulesta", minimum=0, maximum=255)
        timer_sec = self._coerce_int(config.get("timer_sec", max(1, int(round(timeout_seconds)))), field="timer_sec", minimum=1, maximum=16383)
        subheaderserial = self._coerce_int(config.get("subheaderserial", 0), field="subheaderserial", minimum=0, maximum=65535)
        vendor = str(config.get("vendor") or "mitsubishi")
        source_type = str(config.get("source_type") or "plc")
        dry_run = self._coerce_bool(config.get("dry_run", False), field="dry_run")
        byte_order = self._normalize_byte_order(config.get("byte_order", "little"))
        word_swap = self._coerce_bool(config.get("word_swap", False), field="word_swap")
        profiles = self._validate_profiles(config.get("profiles"))

        return {
            **dict(config),
            "host": host,
            "frame_type": frame_type,
            "commtype": commtype,
            "plctype": plctype,
            "port": port,
            "timeout_seconds": timeout_seconds,
            "max_retries": max_retries,
            "network": network,
            "pc": pc,
            "dest_moduleio": dest_moduleio,
            "dest_modulesta": dest_modulesta,
            "timer_sec": timer_sec,
            "subheaderserial": subheaderserial,
            "vendor": vendor,
            "source_type": source_type,
            "dry_run": dry_run,
            "byte_order": byte_order,
            "word_swap": word_swap,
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
        if dry_run and query.get("address") in (None, "") and query.get("device") in (None, ""):
            query = {**query, "address": "D100", "datatype": query.get("datatype", "uint16")}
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
        byte_order = self._normalize_byte_order(point.get("byte_order", self.config.get("byte_order", "little")))
        word_swap = self._coerce_bool(point.get("word_swap", self.config.get("word_swap", False)), field="word_swap")
        string_encoding = self._normalize_string_encoding(point.get("string_encoding", "ascii"))
        string_strip = self._coerce_bool(point.get("string_strip", True), field="string_strip")

        if datatype in VARIABLE_DATATYPES:
            declared_count = point.get("count", point.get("size"))
            if declared_count in (None, ""):
                raise ConfigError(f"point at index {index} requires count/size for datatype {datatype}")
            declared_count = self._coerce_int(declared_count, field="count", minimum=1, maximum=4096)
            read_words = (declared_count + 1) // 2 if normalized["device_kind"] == "word" else declared_count
        else:
            read_words = self._datatype_words(datatype)
            if point.get("count") not in (None, "") and self._coerce_int(point.get("count"), field="count", minimum=1) != read_words:
                raise ConfigError(f"datatype {datatype} requires count={read_words}")
            declared_count = read_words

        if normalized["device_kind"] == "bit":
            if datatype != "bool":
                raise ConfigError(f"device {normalized['device_prefix']} supports datatype bool only")
            if normalized.get("bit") is not None:
                raise ConfigError("bit devices do not support nested .bit addressing")
            read_size = max(declared_count, 1)
        else:
            read_size = max(read_words, 1)
            if normalized.get("bit") is not None and datatype != "bool":
                raise ConfigError("word-bit addressing like D100.3 is only valid for datatype bool")

        name = str(point.get("name") or normalized.get("address") or f"point_{index}")
        domain = self._normalize_domain(point.get("domain", inherited_domain))
        scale = self._coerce_float(point.get("scale", 1.0), field="scale")
        offset = self._coerce_float(point.get("offset", 0.0), field="offset")

        return {
            "name": name,
            "address": normalized["address"],
            "device": normalized["device"],
            "device_prefix": normalized["device_prefix"],
            "device_number": normalized["device_number"],
            "bit": normalized.get("bit"),
            "device_kind": normalized["device_kind"],
            "datatype": datatype,
            "count": declared_count,
            "read_words": read_words,
            "read_size": read_size,
            "domain": domain,
            "scale": scale,
            "offset": offset,
            "string_encoding": string_encoding,
            "string_strip": string_strip,
            "engineering_unit": None if point.get("engineering_unit") in (None, "") else str(point.get("engineering_unit")),
            "byte_order": byte_order,
            "word_swap": word_swap,
            "point_index": index,
        }

    def _parse_explicit_address(self, point: Dict[str, Any]) -> Dict[str, Any]:
        prefix = self._normalize_device_prefix(point.get("device", point.get("device_prefix", point.get("area"))))
        number = self._parse_device_number(prefix, point.get("number", point.get("word", point.get("start"))))
        bit_value = point.get("bit")
        bit = None if bit_value in (None, "") else self._coerce_int(bit_value, field="bit", minimum=0, maximum=15)
        device = self._format_device(prefix, number)
        address = f"{device}.{bit}" if bit is not None else device
        return {
            "address": address,
            "device": device,
            "device_prefix": prefix,
            "device_number": number,
            "bit": bit,
            "device_kind": self._device_kind(prefix),
            "datatype": "bool" if self._device_kind(prefix) == "bit" or bit is not None else "uint16",
        }

    def _parse_address(self, raw_address: str) -> Dict[str, Any]:
        address = raw_address.strip().upper()
        if not address:
            raise ConfigError("address must not be empty")
        if "." in address:
            base_text, bit_text = address.split(".", 1)
            bit = self._coerce_int(bit_text, field="bit", minimum=0, maximum=15)
        else:
            base_text = address
            bit = None
        prefix = self._extract_prefix(base_text)
        number_text = base_text[len(prefix):]
        number = self._parse_device_number(prefix, number_text)
        device = self._format_device(prefix, number, preserve_text=number_text)
        device_kind = self._device_kind(prefix)
        if device_kind == "bit" and bit is not None:
            raise ConfigError("bit devices do not support nested .bit addressing")
        return {
            "address": f"{device}.{bit}" if bit is not None else device,
            "device": device,
            "device_prefix": prefix,
            "device_number": number,
            "bit": bit,
            "device_kind": device_kind,
            "datatype": "bool" if device_kind == "bit" or bit is not None else "uint16",
        }

    def _extract_prefix(self, address: str) -> str:
        for prefix in PREFIX_ORDER:
            if address.startswith(prefix):
                return prefix
        raise ConfigError(f"Unsupported Mitsubishi device prefix in address: {address}")

    def _format_device(self, prefix: str, number: int, preserve_text: Optional[str] = None) -> str:
        if preserve_text not in (None, ""):
            return f"{prefix}{str(preserve_text).upper()}"
        if prefix in HEX_DEVICE_PREFIXES:
            return f"{prefix}{format(number, 'X')}"
        return f"{prefix}{number}"

    def _parse_device_number(self, prefix: str, value: Any) -> int:
        if value in (None, ""):
            raise ConfigError("device number must not be empty")
        text = str(value).strip().upper()
        if not text:
            raise ConfigError("device number must not be empty")
        try:
            if text.startswith("0X"):
                parsed = int(text, 16)
            elif prefix in HEX_DEVICE_PREFIXES:
                parsed = int(text, 16)
            else:
                parsed = int(text, 10)
        except ValueError as exc:
            raise ConfigError(f"Invalid device number for {prefix}: {value}") from exc
        if parsed < 0:
            raise ConfigError("device number must be >= 0")
        return parsed

    def _device_kind(self, prefix: str) -> str:
        return "bit" if prefix in BIT_DEVICE_PREFIXES else "word"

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
        group = self._group_points([point])[0]
        block, retry_meta = self._read_group(group)
        record = self._record_from_point(point, block, group=group)
        metadata.update({"address": point["address"], "datatype": point["datatype"], "read_size": point["read_size"], **retry_meta})
        return self.ok(source, point["domain"], [record], metadata)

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
                records.append(self._record_from_point(point, block, group=group, simulated=dry_run))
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
                "device_prefixes": sorted({point["device_prefix"] for point in normalized["points"]}),
                "points": [self._point_trace(point) for point in normalized["points"]],
            },
        }
        metadata = {k: v for k, v in metadata.items() if v not in (None, {}, [])}
        return self.ok(source, domain, records, metadata)

    def _group_points(self, points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sorted_points = sorted(points, key=lambda item: (item["device_kind"], item["device_prefix"], item["device_number"], item["read_size"], item["bit"] if item["bit"] is not None else -1))
        groups: List[Dict[str, Any]] = []
        for point in sorted_points:
            start_number = point["device_number"]
            end_number = start_number + max(point["read_size"], 1)
            if groups:
                current = groups[-1]
                same_space = current["device_kind"] == point["device_kind"] and current["device_prefix"] == point["device_prefix"]
                contiguous = start_number <= current["device_end"]
                if same_space and contiguous:
                    current["points"].append(point)
                    current["device_end"] = max(current["device_end"], end_number)
                    current["read_size"] = current["device_end"] - current["device_start"]
                    continue
            groups.append({
                "device_kind": point["device_kind"],
                "device_prefix": point["device_prefix"],
                "device_start": start_number,
                "device_end": end_number,
                "read_size": max(point["read_size"], 1),
                "head_device": self._format_device(point["device_prefix"], start_number),
                "points": [point],
            })
        return groups

    def _read_group(self, group: Dict[str, Any]) -> Tuple[Any, Dict[str, Any]]:
        self._ensure_connected()

        def _do_read():
            with self._client_lock:
                if group["device_kind"] == "word":
                    payload = self.client.batchread_wordunits(headdevice=group["head_device"], readsize=group["read_size"])
                else:
                    payload = self.client.batchread_bitunits(headdevice=group["head_device"], readsize=group["read_size"])
            return payload

        try:
            return self.with_retry(_do_read)
        except Exception as exc:
            if not is_transient_exception(exc):
                raise
            self._reconnect()
            return self.with_retry(_do_read)

    def _record_from_point(self, point: Dict[str, Any], block: Any, *, group: Dict[str, Any], simulated: bool = False) -> Dict[str, Any]:
        decoded = self._decode_value(point, block, group=group)
        record = {
            "name": point["name"],
            "address": point["address"],
            "device": point["device"],
            "device_prefix": point["device_prefix"],
            "device_number": point["device_number"],
            "bit": point["bit"],
            "datatype": point["datatype"],
            "value": decoded,
            "decoded": decoded,
            "raw": self._raw_for_point(point, block, group=group),
            "quality": "simulated" if simulated else "good",
            "domain": point["domain"],
        }
        if point.get("engineering_unit"):
            record["engineering_unit"] = point["engineering_unit"]
        if point["datatype"] == "string":
            record["string_encoding"] = point["string_encoding"]
        return record

    def _decode_value(self, point: Dict[str, Any], block: Any, *, group: Dict[str, Any]) -> Any:
        datatype = point["datatype"]
        if point["device_kind"] == "bit":
            bit_values = self._slice_bit_values(point, block, group=group)
            return bool(bit_values[0])

        if datatype == "bool":
            words = self._slice_word_values(point, block, group=group)
            word_value = int(words[0]) & 0xFFFF
            return bool((word_value >> int(point["bit"] or 0)) & 0x01)

        if datatype == "bytes":
            raw_bytes = self._slice_word_bytes(point, block, group=group)
            return list(raw_bytes[: point["count"]])
        if datatype == "string":
            raw_bytes = self._slice_word_bytes(point, block, group=group)
            text = raw_bytes[: point["count"]].decode(point["string_encoding"], errors="replace")
            return text.rstrip("\x00 ") if point.get("string_strip", True) else text

        words = self._slice_word_values(point, block, group=group)
        if datatype == "uint16":
            value = self._decode_int16(words[0], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int16":
            value = self._decode_int16(words[0], signed=True)
            return self._apply_scale(value, point)
        payload = self._words_to_bytes(words, point)
        if datatype == "uint32":
            value = int.from_bytes(payload[:4], byteorder=point["byte_order"], signed=False)
            return self._apply_scale(value, point)
        if datatype == "int32":
            value = int.from_bytes(payload[:4], byteorder=point["byte_order"], signed=True)
            return self._apply_scale(value, point)
        if datatype == "float32":
            fmt = "<f" if point["byte_order"] == "little" else ">f"
            value = struct.unpack(fmt, payload[:4])[0]
            return self._apply_scale(value, point)
        raise ConfigError(f"Unsupported datatype: {datatype}")

    def _decode_int16(self, word: Any, *, signed: bool) -> int:
        raw = int(word) & 0xFFFF
        if not signed:
            return raw
        if raw & 0x8000:
            return raw - 0x10000
        return raw

    def _slice_bit_values(self, point: Dict[str, Any], block: Any, *, group: Dict[str, Any]) -> List[bool]:
        if not isinstance(block, list):
            raise ReadError("Expected list response for bit read", details={"response_type": block.__class__.__name__})
        offset = point["device_number"] - group["device_start"]
        values = block[offset: offset + point["read_size"]]
        if len(values) < point["read_size"]:
            raise ReadError(f"Response shorter than expected for {point['address']}")
        return [bool(value) for value in values]

    def _slice_word_values(self, point: Dict[str, Any], block: Any, *, group: Dict[str, Any]) -> List[int]:
        if not isinstance(block, list):
            raise ReadError("Expected list response for word read", details={"response_type": block.__class__.__name__})
        offset = point["device_number"] - group["device_start"]
        values = block[offset: offset + point["read_words"]]
        if len(values) < point["read_words"]:
            raise ReadError(f"Response shorter than expected for {point['address']}")
        return [int(value) & 0xFFFF for value in values]

    def _slice_word_bytes(self, point: Dict[str, Any], block: Any, *, group: Dict[str, Any]) -> bytes:
        words = self._slice_word_values(point, block, group=group)
        return self._words_to_bytes(words, point)

    def _words_to_bytes(self, words: List[int], point: Dict[str, Any]) -> bytes:
        chunks = [int(word & 0xFFFF).to_bytes(2, byteorder=point["byte_order"], signed=False) for word in words]
        if point.get("word_swap") and len(chunks) > 1:
            chunks = list(reversed(chunks))
        return b"".join(chunks)

    def _raw_for_point(self, point: Dict[str, Any], block: Any, *, group: Dict[str, Any]) -> List[Any]:
        if point["device_kind"] == "bit":
            return [int(value) for value in self._slice_bit_values(point, block, group=group)]
        return list(self._slice_word_bytes(point, block, group=group))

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
            "device": point["device"],
            "device_prefix": point["device_prefix"],
            "device_number": point["device_number"],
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

    def _dry_run_block(self, group: Dict[str, Any]) -> List[int]:
        if group["device_kind"] == "bit":
            return [1 if idx % 2 == 0 else 0 for idx in range(max(group["read_size"], 1))]
        return [((group["device_start"] * 7) + idx) & 0xFFFF for idx in range(max(group["read_size"], 1))]


    def _session_summary(self) -> Dict[str, Any]:
        if not self.config:
            return {}
        return {
            "transport": "mitsubishi_mc_protocol_tcp",
            "host": self.config.get("host"),
            "port": self.config.get("port"),
            "frame_type": self.config.get("frame_type"),
            "plctype": self.config.get("plctype"),
            "commtype": self.config.get("commtype"),
            "network": self.config.get("network"),
            "pc": self.config.get("pc"),
            "dest_moduleio": self.config.get("dest_moduleio"),
            "dest_modulesta": self.config.get("dest_modulesta"),
            "connected": bool(self.connected),
            "dry_run": bool(self.config.get("dry_run")),
        }

    def _point_trace(self, point: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "name": point.get("name"),
            "address": point.get("address"),
            "device": point.get("device"),
            "device_prefix": point.get("device_prefix"),
            "device_number": point.get("device_number"),
            "bit": point.get("bit"),
            "datatype": point.get("datatype"),
            "read_words": point.get("read_words"),
        }

    def _load_pymcprotocol(self):
        if self._modules:
            return self._modules["pymcprotocol"]
        try:
            module = importlib.import_module("pymcprotocol")
        except ImportError as exc:
            raise PermanentConnectionError(
                "The Python 'pymcprotocol' package is required for live Mitsubishi MC Protocol connectivity; install requirements/ot.txt",
                details={"dependency": "pymcprotocol"},
            ) from exc
        self._modules = {"pymcprotocol": module}
        return module

    def _build_client(self, module: Any):
        frame_type = self.config["frame_type"]
        if frame_type == "3e":
            factory = getattr(module, "Type3E", None)
        else:
            factory = getattr(module, "Type4E", None)
        if factory is None:
            raise PermanentConnectionError(f"pymcprotocol does not expose client for frame type {frame_type}", details={"frame_type": frame_type})
        client = factory(plctype=self.config["plctype"])
        if frame_type == "4e" and hasattr(client, "set_subheaderserial"):
            client.set_subheaderserial(self.config["subheaderserial"])
        return client

    def _apply_access_options(self, client: Any) -> None:
        client.setaccessopt(
            commtype=self.config["commtype"],
            network=self.config["network"],
            pc=self.config["pc"],
            dest_moduleio=self.config["dest_moduleio"],
            dest_modulesta=self.config["dest_modulesta"],
            timer_sec=self.config["timer_sec"],
        )

    def _connect_client(self, client: Any) -> None:
        result = client.connect(self.config["host"], self.config["port"])
        if result is False:
            raise TransientConnectionError("MC Protocol connect returned False")

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise TransientConnectionError("Connector is not connected")

    def _reconnect(self) -> None:
        if not self.config:
            raise TransientConnectionError("No saved Mitsubishi MC Protocol configuration available for reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        self.disconnect()
        if not self.connect(reconnect_config):
            message = (self._last_connect_error or {}).get("message", "Reconnection to Mitsubishi MC Protocol failed")
            details = (self._last_connect_error or {}).get("details", {})
            raise TransientConnectionError(message, details=details)

    def _safe_identity(self) -> Dict[str, Any]:
        return {
            "frame_type": self.config.get("frame_type"),
            "plctype": self.config.get("plctype"),
            "commtype": self.config.get("commtype"),
            "network": self.config.get("network"),
            "pc": self.config.get("pc"),
            "dest_moduleio": self.config.get("dest_moduleio"),
            "dest_modulesta": self.config.get("dest_modulesta"),
        }

    def _safe_cpu_info(self) -> Dict[str, Any]:
        if not self.client or not hasattr(self.client, "read_cputype"):
            return {}
        try:
            result, meta = self.with_retry(lambda: self.client.read_cputype())
        except Exception:
            return {}
        if isinstance(result, tuple) and len(result) >= 2:
            cpu_type, cpu_code = result[0], result[1]
        else:
            cpu_type, cpu_code = result, None
        payload = {"cpu_type": cpu_type, "cpu_code": cpu_code}
        payload.update(meta)
        return payload

    def _normalize_frame_type(self, value: Any) -> str:
        normalized = FRAME_TYPE_ALIASES.get(None if value is None else str(value).strip().lower())
        if not normalized:
            raise ConfigError("frame_type must be one of: 3e, 4e")
        return normalized

    def _normalize_commtype(self, value: Any) -> str:
        normalized = COMM_TYPE_ALIASES.get(None if value is None else str(value).strip().lower())
        if not normalized:
            raise ConfigError("commtype must be one of: binary, ascii")
        return normalized

    def _normalize_plctype(self, value: Any) -> str:
        normalized = PLC_TYPE_ALIASES.get(None if value is None else str(value).strip().lower())
        if not normalized:
            raise ConfigError('plctype must be one of: Q, L, QnA, iQ-L, iQ-R')
        return normalized

    def _normalize_device_prefix(self, value: Any) -> str:
        prefix = str(value or "").strip().upper()
        if prefix not in BIT_DEVICE_PREFIXES and prefix not in WORD_DEVICE_PREFIXES:
            raise ConfigError("device must be a supported Mitsubishi device prefix")
        return prefix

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
            raise ConfigError("byte_order must be one of: little, big")
        return normalized

    def _datatype_words(self, datatype: str) -> int:
        if datatype in WORD_DATATYPES:
            return WORD_DATATYPES[datatype]
        if datatype in BIT_DATATYPES:
            return BIT_DATATYPES[datatype]
        raise ConfigError(f"datatype {datatype} requires explicit count")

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
        elif "pymcprotocol" in lowered and "required" in lowered:
            code = "dependency_missing"
        elif "device" in lowered and "unsupported" in lowered:
            code = "config_error"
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

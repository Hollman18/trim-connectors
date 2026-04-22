from __future__ import annotations

import csv
import json
import math
import struct
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception


ADDRESS_BASE_ALIASES = {
    "0": "zero",
    "zero": "zero",
    "zero_based": "zero",
    "0-based": "zero",
    "1": "one",
    "one": "one",
    "one_based": "one",
    "1-based": "one",
}

BYTE_ORDER_ALIASES = {
    None: "big",
    "": "big",
    "big": "big",
    "be": "big",
    "msb": "big",
    "little": "little",
    "le": "little",
    "lsb": "little",
}

WORD_ORDER_ALIASES = {
    None: "big",
    "": "big",
    "big": "big",
    "msw": "big",
    "high_low": "big",
    "little": "little",
    "lsw": "little",
    "low_high": "little",
}

REGISTER_DATATYPES = {
    "uint16": 1,
    "int16": 1,
    "uint32": 2,
    "int32": 2,
    "float32": 2,
    "uint64": 4,
    "int64": 4,
    "float64": 4,
}

VARIABLE_COUNT_DATATYPES = {"string"}
BIT_DATATYPES = {"bool": 1}

DATATYPE_ALIASES = {
    "register": "uint16",
    "word": "uint16",
    "uint16": "uint16",
    "int16": "int16",
    "uint32": "uint32",
    "dword": "uint32",
    "int32": "int32",
    "float": "float32",
    "float32": "float32",
    "ieee754": "float32",
    "uint64": "uint64",
    "qword": "uint64",
    "int64": "int64",
    "float64": "float64",
    "double": "float64",
    "string": "string",
    "ascii": "string",
    "text": "string",
    "bool": "bool",
    "bit": "bool",
}


class AbbAc500Connector(BaseConnector):
    """ABB AC500 connector via Modbus TCP northbound exposure.

    Honest scope:
    - Reads ABB AC500/AC500-eCo/related PLC data when exposed via Modbus TCP.
    - Optional CSV/JSON register catalogs for tag/name resolution and metadata.
    - Profiles for stable named point groups.

    Explicitly out of scope here:
    - Native ABB engineering/project file parsing.
    - Universal symbolic browse from the PLC (Modbus does not provide it).
    - Write/force/command operations.
    - Pretending to validate a real register map without a field-provided map.
    """

    connector_id = "abb_ac500"
    auth_type = "ip_port"
    category = "plc"
    timeout_seconds = 10
    max_retries = 2

    SUPPORTED_FUNCTIONS = {
        "holding": "read_holding_registers",
        "input": "read_input_registers",
        "coil": "read_coils",
        "discrete": "read_discrete_inputs",
    }

    COUNT_LIMITS = {
        "holding": 125,
        "input": 125,
        "coil": 2000,
        "discrete": 2000,
    }

    def __init__(self) -> None:
        super().__init__()
        self._config: Dict[str, Any] = {}
        self._catalog: List[Dict[str, Any]] = []
        self._catalog_indexes: Dict[str, Dict[str, Dict[str, Any]]] = {
            "name": {},
            "tag": {},
            "address": {},
        }

    def connect(self, config: dict) -> bool:
        try:
            self.disconnect()
            normalized = self._normalize_config(config)
            self._config = normalized
            self._catalog, self._catalog_indexes = self._load_catalog(normalized)
            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.total_time_budget_seconds = max(float(self.timeout_seconds), 1.0)
            self.source(
                host=normalized["host"],
                source_type="plc",
                vendor="abb",
                extra={
                    "product": "AC500",
                    "transport": "modbus_tcp",
                    "port": normalized["port"],
                    "unit": normalized["unit"],
                    "address_base": normalized["address_base"],
                },
            )
            if normalized["dry_run"]:
                self.connected = True
                self.client = None
                return True
            client = self._build_client(normalized)
            connected, _meta = self.with_retry(lambda: bool(client.connect()))
            if not connected:
                raise TransientConnectionError("Unable to establish AC500 Modbus TCP connection")
            self.client = client
            self.connected = True
            return True
        except Exception as exc:
            log_event("error", "abb_ac500.connect_failed", connector=self.connector_id, error=str(exc))
            self.connected = False
            self.client = None
            self._config = {}
            self._catalog = []
            self._catalog_indexes = {"name": {}, "tag": {}, "address": {}}
            return False

    def disconnect(self) -> None:
        client = getattr(self, "client", None)
        if client and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="abb", extra={"product": "AC500", "transport": "modbus_tcp"})
        try:
            normalized = self._normalize_query(query)
            if normalized["mode"] == "single":
                payload = self._read_single(normalized, source)
            else:
                payload = self._read_points(normalized, source)
            payload["elapsed_seconds"] = round(float(time.time() - start), 3)
            return payload
        except Exception as exc:
            code = getattr(exc, "code", "exception")
            details = getattr(exc, "details", {}) if hasattr(exc, "details") else {}
            return self.fail(source, str(exc), time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="abb", extra={"product": "AC500", "transport": "modbus_tcp"})
        try:
            if self._config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self._config.get("host"),
                        "port": self._config.get("port"),
                        "unit": self._config.get("unit"),
                        "catalog_records": len(self._catalog),
                    }],
                    {
                        "mode": "dry_run",
                        "preflight_summary": self._build_preflight_summary("dry_run"),
                        "profile_summaries": self._profile_summary(),
                    },
                    time.time() - start,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self._config.get("host"),
                    "port": self._config.get("port"),
                    "unit": self._config.get("unit"),
                    "catalog_records": len(self._catalog),
                }],
                {
                    "mode": "live",
                    "preflight_summary": self._build_preflight_summary("live"),
                    "profile_summaries": self._profile_summary(),
                },
                time.time() - start,
            )
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "exception"))

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="plc", vendor="abb", extra={"product": "AC500", "transport": "modbus_tcp"})
        items: List[Dict[str, Any]] = [
            {
                "type": "notes",
                "source": source,
                "product": "ABB AC500",
                "transport": "Modbus TCP",
                "relation": [
                    "This connector intentionally targets ABB AC500 PLC data exposed through Modbus TCP.",
                    "Modbus has no universal symbolic browse surface, so catalogs/profiles are the honest runtime-facing mechanism for named points.",
                    "Final field validation still depends on the real ABB project/register map, unit ids and network reachability.",
                ],
            },
            {
                "type": "preflight",
                "source": source,
                "summary": self._build_preflight_summary("dry_run" if self._config.get("dry_run") else "live"),
            },
            {
                "type": "functions",
                "source": source,
                "items": [
                    {"function": "holding", "max_count": 125, "typical_use": "process values, counters, setpoints"},
                    {"function": "input", "max_count": 125, "typical_use": "read-only measurements and diagnostics"},
                    {"function": "coil", "max_count": 2000, "typical_use": "commands and boolean states"},
                    {"function": "discrete", "max_count": 2000, "typical_use": "alarms and boolean feedback"},
                ],
            },
            {
                "type": "profiles",
                "source": source,
                "available_profiles": sorted(self._config.get("profiles", {}).keys()) if self._config else [],
                "profile_summaries": self._profile_summary(),
            },
        ]
        if self._catalog:
            items.append({
                "type": "catalog_preview",
                "source": source,
                "count": len(self._catalog),
                "items": self._catalog[: min(int(self._config.get("catalog_preview_limit", 25)), len(self._catalog))],
            })
        else:
            items.append({
                "type": "limitations",
                "source": source,
                "note": "No register catalog loaded. AC500 named discovery is therefore limited to generic Modbus function guidance and any configured profiles.",
            })
        return items

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        resolved = self.resolve_config(config or {})
        host = str(resolved.get("host", "")).strip()
        if not host:
            raise ConfigError("host is required")
        port = int(resolved.get("port", 502))
        if port < 1 or port > 65535:
            raise ConfigError("port must be between 1 and 65535")
        unit = int(resolved.get("unit", 1))
        if unit < 0 or unit > 255:
            raise ConfigError("unit must be between 0 and 255")
        timeout_seconds = float(resolved.get("timeout_seconds", self.timeout_seconds))
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ConfigError("timeout_seconds must be between 0 and 120")
        max_retries = int(resolved.get("max_retries", self.max_retries))
        if max_retries < 0 or max_retries > 10:
            raise ConfigError("max_retries must be between 0 and 10")
        address_base = self._normalize_address_base(resolved.get("address_base", "zero"))
        profiles = self._validate_profiles(resolved.get("profiles"), default_unit=unit, default_address_base=address_base)
        normalized = dict(resolved)
        normalized.update(
            {
                "host": host,
                "port": port,
                "unit": unit,
                "timeout_seconds": timeout_seconds,
                "max_retries": max_retries,
                "address_base": address_base,
                "dry_run": bool(resolved.get("dry_run", False)),
                "byte_order": self._normalize_byte_order(resolved.get("byte_order", "big")),
                "word_order": self._normalize_word_order(resolved.get("word_order", "big")),
                "catalog_case_sensitive": bool(resolved.get("catalog_case_sensitive", False)),
                "catalog_format": str(resolved.get("catalog_format", "auto")).lower(),
                "catalog_preview_limit": int(resolved.get("catalog_preview_limit", 25)),
                "profiles": profiles,
            }
        )
        if normalized["catalog_format"] not in {"auto", "csv", "json"}:
            raise ConfigError("catalog_format must be auto, csv or json")
        catalog_path = normalized.get("register_catalog_path") or normalized.get("tag_catalog_path")
        if catalog_path and not Path(str(catalog_path)).exists():
            raise ConfigError(f"register catalog file not found: {catalog_path}")
        return normalized

    def _normalize_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = self._apply_profile(dict(query or {}))
        if effective.get("point") is not None and effective.get("points") is None:
            effective["points"] = [effective["point"]]
        points = effective.get("points")
        if points is not None:
            return {
                "mode": "points",
                "dry_run": bool(effective.get("dry_run", False)),
                "profile": effective.get("profile"),
                "points": [self._normalize_point(point, index) for index, point in enumerate(points)],
            }
        return self._normalize_single_query(effective)

    def _normalize_single_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        if query.get("address") in (None, "") and (query.get("tag") not in (None, "") or query.get("name") not in (None, "")):
            catalog_item = self._resolve_catalog_reference(str(query.get("tag") or query.get("name")))
            merged = dict(catalog_item)
            merged.update(query)
            query = merged
        function = str(query.get("function", "holding")).strip().lower()
        if function not in self.SUPPORTED_FUNCTIONS:
            raise ConfigError("function must be one of: holding, input, coil, discrete")
        if query.get("address") in (None, ""):
            raise ConfigError("address is required unless tag/name resolves through a catalog or profile")
        address_base = self._normalize_address_base(query.get("address_base", self._config.get("address_base", "zero")))
        requested_address, wire_address = self._normalize_address(int(query.get("address")), address_base)
        datatype = self._normalize_datatype(function, query.get("datatype"), query.get("count"), strict_count=(query.get("datatype") not in (None, "")))
        count = int(query.get("count", self._datatype_word_count(datatype))) if datatype not in VARIABLE_COUNT_DATATYPES else int(query["count"])
        max_count = self.COUNT_LIMITS[function]
        if count < 1 or count > max_count:
            raise ConfigError(f"count must be between 1 and {max_count} for function {function}")
        return {
            "mode": "single",
            "dry_run": bool(query.get("dry_run", False)),
            "profile": query.get("profile"),
            "name": str(query.get("name") or query.get("tag") or f"{function}_{requested_address}"),
            "tag": query.get("tag") or query.get("name"),
            "function": function,
            "address": requested_address,
            "wire_address": wire_address,
            "address_base": address_base,
            "count": count,
            "unit": int(query.get("unit", self._config.get("unit", 1))),
            "datatype": datatype,
            "byte_order": self._normalize_byte_order(query.get("byte_order", self._config.get("byte_order", "big"))),
            "word_order": self._normalize_word_order(query.get("word_order", self._config.get("word_order", "big"))),
            "scale": float(query.get("scale", 1.0)),
            "offset": float(query.get("offset", 0.0)),
            "engineering_unit": query.get("engineering_unit"),
            "domain": str(query.get("domain", "raw")),
            "description": query.get("description"),
            "controller": query.get("controller"),
            "area": query.get("area"),
            "profile_origin": query.get("profile_origin"),
            "string_encoding": str(query.get("string_encoding", "ascii")),
            "string_strip": bool(query.get("string_strip", True)),
        }

    def _normalize_point(self, point: Dict[str, Any], index: int) -> Dict[str, Any]:
        if not isinstance(point, dict):
            raise ConfigError(f"point at index {index} must be an object")
        effective = dict(point)
        if effective.get("address") in (None, "") and (effective.get("tag") not in (None, "") or effective.get("name") not in (None, "")):
            catalog_item = self._resolve_catalog_reference(str(effective.get("tag") or effective.get("name")))
            merged = dict(catalog_item)
            merged.update(effective)
            effective = merged
        if effective.get("address") in (None, ""):
            raise ConfigError(f"point at index {index} requires address or resolvable tag/name")
        normalized = self._normalize_single_query(effective)
        normalized["point_index"] = index
        return normalized

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        profile_name = query.get("profile")
        if profile_name in (None, ""):
            return query
        profile = self._config.get("profiles", {}).get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(query)
        merged["profile"] = str(profile_name)
        if "points" not in query and profile.get("points"):
            merged["points"] = list(profile["points"])
        return merged

    def _validate_profiles(self, profiles: Any, *, default_unit: int, default_address_base: str) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, "", {}):
            return {}
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        validated: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            points = profile.get("points")
            if not isinstance(points, list) or not points:
                raise ConfigError(f"profile {name} must define a non-empty points list")
            defaults = {
                "unit": int(profile.get("unit", default_unit)),
                "address_base": self._normalize_address_base(profile.get("address_base", default_address_base)),
                "byte_order": self._normalize_byte_order(profile.get("byte_order", "big")),
                "word_order": self._normalize_word_order(profile.get("word_order", "big")),
                "domain": str(profile.get("domain", "raw")),
            }
            profile_points = []
            for point in points:
                if not isinstance(point, dict):
                    raise ConfigError(f"profile {name} point entries must be objects")
                merged = dict(defaults)
                merged.update(point)
                profile_points.append(merged)
            validated[str(name)] = {
                "name": str(name),
                "domain": defaults["domain"],
                "points": profile_points,
            }
        return validated

    def _profile_summary(self) -> List[Dict[str, Any]]:
        summary: List[Dict[str, Any]] = []
        for name, profile in sorted((self._config.get("profiles") or {}).items()):
            points = profile.get("points", [])
            summary.append({
                "name": name,
                "point_count": len(points),
                "domain": profile.get("domain", "raw"),
            })
        return summary

    def _build_preflight_summary(self, mode: str) -> Dict[str, Any]:
        return {
            "mode": mode,
            "executed": True,
            "transport": "modbus_tcp",
            "host": self._config.get("host"),
            "port": self._config.get("port", 502),
            "unit": self._config.get("unit", 1),
            "address_base": self._config.get("address_base", "zero"),
            "default_byte_order": self._config.get("byte_order", "big"),
            "default_word_order": self._config.get("word_order", "big"),
            "catalog_records": len(self._catalog),
            "profile_count": len(self._config.get("profiles", {})),
            "limitations": [
                "AC500 symbolic browse is not universal over Modbus TCP.",
                "Real validation still depends on a field-provided ABB register map or validated exported catalog.",
            ],
        }

    def _resolve_catalog_reference(self, value: str) -> Dict[str, Any]:
        key = value if self._config.get("catalog_case_sensitive", False) else value.lower()
        entry = self._catalog_indexes.get("name", {}).get(key) or self._catalog_indexes.get("tag", {}).get(key)
        if not entry:
            raise ConfigError(f"Unknown catalog tag/name: {value}")
        return dict(entry)

    def _load_catalog(self, config: Dict[str, Any]) -> tuple[List[Dict[str, Any]], Dict[str, Dict[str, Dict[str, Any]]]]:
        path_value = config.get("register_catalog_path") or config.get("tag_catalog_path")
        if not path_value:
            return [], {"name": {}, "tag": {}, "address": {}}
        path = Path(str(path_value))
        fmt = str(config.get("catalog_format", "auto")).lower()
        if fmt == "auto":
            fmt = "json" if path.suffix.lower() == ".json" else "csv"
        if fmt == "json":
            raw = json.loads(path.read_text())
            if isinstance(raw, dict):
                raw = raw.get("records") or raw.get("items") or []
            if not isinstance(raw, list):
                raise ConfigError("JSON register catalog must be a list or object with records/items")
            rows = [self._normalize_catalog_row(item) for item in raw if isinstance(item, dict)]
        else:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle, delimiter=str(config.get("catalog_delimiter", ",") or ","))
                rows = [self._normalize_catalog_row(dict(row)) for row in reader]
        rows = [row for row in rows if row.get("address") is not None]
        indexes = {"name": {}, "tag": {}, "address": {}}
        case_sensitive = bool(config.get("catalog_case_sensitive", False))
        for row in rows:
            for key_name in ("name", "tag"):
                value = row.get(key_name)
                if value:
                    normalized = value if case_sensitive else str(value).lower()
                    indexes[key_name].setdefault(normalized, row)
            indexes["address"][str(row["address"])] = row
        return rows, indexes

    def _normalize_catalog_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        clean = {str(k).strip(): self._stringify(v) for k, v in row.items()}
        function = str(clean.get("function") or clean.get("register_type") or "holding").lower()
        datatype = str(clean.get("datatype") or clean.get("type") or ("bool" if function in {"coil", "discrete"} else "uint16")).lower()
        address_raw = clean.get("address") or clean.get("register") or clean.get("offset")
        if address_raw in (None, ""):
            raise ConfigError("catalog rows must include address/register/offset")
        payload = {
            "name": clean.get("name") or clean.get("tag") or clean.get("symbol"),
            "tag": clean.get("tag") or clean.get("name") or clean.get("symbol"),
            "address": int(address_raw),
            "function": function,
            "datatype": datatype,
            "count": int(clean.get("count") or (REGISTER_DATATYPES.get(DATATYPE_ALIASES.get(datatype, datatype), 1) if DATATYPE_ALIASES.get(datatype, datatype) != "string" else 1)),
            "description": clean.get("description") or clean.get("comment"),
            "controller": clean.get("controller") or clean.get("plc") or clean.get("device"),
            "area": clean.get("area") or clean.get("line") or clean.get("section"),
            "engineering_unit": clean.get("engineering_unit") or clean.get("unit") or clean.get("eu"),
            "domain": clean.get("domain") or "raw",
            "address_base": clean.get("address_base") or self._config.get("address_base", "zero"),
        }
        return payload

    def _build_client(self, config: Dict[str, Any]):
        from pymodbus.client import ModbusTcpClient

        return ModbusTcpClient(host=config["host"], port=config["port"], timeout=config["timeout_seconds"])

    def _ensure_connected(self) -> None:
        if self._config.get("dry_run"):
            return
        if self.connected and self.client:
            return
        raise TransientConnectionError("Not connected")

    def _request_kwargs(self, method, *, address: int, count: int, unit: int) -> Dict[str, Any]:
        import inspect

        kwargs = {"address": address, "count": count}
        try:
            params = inspect.signature(method).parameters
        except (TypeError, ValueError):
            params = {}
        if "device_id" in params:
            kwargs["device_id"] = unit
        elif "slave" in params:
            kwargs["slave"] = unit
        elif "unit" in params:
            kwargs["unit"] = unit
        else:
            kwargs["slave"] = unit
        return kwargs

    def _execute_block_read(self, point: Dict[str, Any]) -> tuple[List[Any], Dict[str, Any], str]:
        if point["dry_run"]:
            return self._dry_run_values_for_point(point), {"attempts": 1, "retried": False, "mode": "dry_run"}, "DryRunResponse"
        self._ensure_connected()
        method = getattr(self.client, self.SUPPORTED_FUNCTIONS[point["function"]], None)
        if not callable(method):
            raise ReadError(f"Modbus client does not support {self.SUPPORTED_FUNCTIONS[point['function']]}")
        kwargs = self._request_kwargs(method, address=point["wire_address"], count=point["count"], unit=point["unit"])
        try:
            response, retry_meta = self.with_retry(lambda: method(**kwargs))
        except Exception as exc:
            if is_transient_exception(exc):
                raise TransientConnectionError(str(exc))
            raise
        if getattr(response, "isError", lambda: False)():
            raise ReadError("Modbus read returned protocol exception", details={"exception_code": getattr(response, "exception_code", None)})
        if hasattr(response, "registers") and response.registers is not None:
            values = list(response.registers)
        elif hasattr(response, "bits") and response.bits is not None:
            values = list(response.bits)[: point["count"]]
        else:
            raise ReadError("Modbus response has no registers/bits payload")
        if len(values) < point["count"]:
            raise ReadError("Modbus response shorter than requested count")
        return values[: point["count"]], retry_meta, response.__class__.__name__

    def _read_single(self, point: Dict[str, Any], source: Dict[str, Any]) -> dict:
        values, retry_meta, response_type = self._execute_block_read(point)
        records = self._records_from_point(point, values)
        return self.ok(
            source,
            point["domain"],
            records,
            {
                "mode": "dry_run" if point["dry_run"] else "live",
                "record_count": len(records),
                "response_type": response_type,
                "query_trace": {
                    "mode": "single",
                    "name": point.get("name"),
                    "function": point["function"],
                    "address": point["address"],
                    "wire_address": point["wire_address"],
                    "count": point["count"],
                    "unit": point["unit"],
                    "datatype": point["datatype"],
                },
                "preflight_summary": self._build_preflight_summary("dry_run" if point["dry_run"] else "live"),
                **retry_meta,
            },
        )

    def _read_points(self, payload: Dict[str, Any], source: Dict[str, Any]) -> dict:
        records: List[Dict[str, Any]] = []
        grouped = self._group_points(payload["points"])
        response_types: List[str] = []
        attempts = 0
        retried = False
        errors: List[Dict[str, Any]] = []
        for group in grouped:
            try:
                values, retry_meta, response_type = self._execute_block_read(group)
                response_types.append(response_type)
                attempts += int(retry_meta.get("attempts", 1))
                retried = retried or bool(retry_meta.get("retried", False))
                for point in group["points"]:
                    offset = point["wire_address"] - group["wire_address"]
                    point_values = values[offset: offset + point["count"]]
                    records.extend(self._records_from_point(point, point_values))
            except Exception as exc:
                errors.append({"group_start": group["wire_address"], "message": str(exc), "code": getattr(exc, "code", "read_error")})
        metadata = {
            "mode": "dry_run" if payload["dry_run"] else "live",
            "profile": payload.get("profile"),
            "point_count": len(payload["points"]),
            "grouped_requests": len(grouped),
            "record_count": len(records),
            "attempts": attempts or len(grouped),
            "retried": retried,
            "response_types": sorted(set(response_types)),
            "query_trace": {
                "mode": "points",
                "profile": payload.get("profile"),
                "point_names": [point["name"] for point in payload["points"]],
                "group_count": len(grouped),
            },
            "preflight_summary": self._build_preflight_summary("dry_run" if payload["dry_run"] else "live"),
        }
        domain = records[0]["domain"] if records and all(item["domain"] == records[0]["domain"] for item in records) else "raw"
        if records and errors:
            return self.partial(source, domain, records, metadata, error={"code": "partial_read", "message": "Some AC500 point groups could not be read", "details": {"errors": errors}})
        if errors:
            first = errors[0]
            return self.fail(source, first["message"], code=first["code"], details={"errors": errors})
        return self.ok(source, domain, records, metadata)

    def _records_from_point(self, point: Dict[str, Any], values: List[Any]) -> List[Dict[str, Any]]:
        if point["datatype"] == "bool" and point["function"] in {"coil", "discrete"}:
            return [self._record_from_decoded(point, bool(values[0]), bool(values[0]))]
        if point["datatype"] == "string":
            decoded = self._decode_register_value(values, point)
            return [self._record_from_decoded(point, list(values), decoded)]
        required_count = self._datatype_word_count(point["datatype"])
        if point["count"] == required_count:
            decoded = self._decode_register_value(values, point)
            if isinstance(decoded, (int, float)) and not isinstance(decoded, bool):
                decoded = (decoded * point["scale"]) + point["offset"]
                if not math.isfinite(float(decoded)):
                    raise ReadError("Decoded numeric value is not finite")
            return [self._record_from_decoded(point, list(values), decoded)]
        records = []
        for index, value in enumerate(values):
            records.append({
                "name": f"{point['name']}_{index}",
                "tag": point.get("tag"),
                "address": point["address"] + index,
                "wire_address": point["wire_address"] + index,
                "value": value,
                "raw": value,
                "decoded": value,
                "quality": "simulated" if point["dry_run"] else "good",
                "unit": point["unit"],
                "function": point["function"],
                "datatype": "block",
                "domain": point["domain"],
            })
        return records

    def _record_from_decoded(self, point: Dict[str, Any], raw: Any, decoded: Any) -> Dict[str, Any]:
        record = {
            "name": point["name"],
            "tag": point.get("tag"),
            "address": point["address"],
            "wire_address": point["wire_address"],
            "value": decoded,
            "raw": raw,
            "decoded": decoded,
            "quality": "simulated" if point["dry_run"] else "good",
            "unit": point["unit"],
            "function": point["function"],
            "datatype": point["datatype"],
            "domain": point["domain"],
            "description": point.get("description"),
            "controller": point.get("controller"),
            "area": point.get("area"),
        }
        if point.get("engineering_unit"):
            record["engineering_unit"] = point["engineering_unit"]
        return record

    def _group_points(self, points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sorted_points = sorted(points, key=lambda item: (item["function"], item["unit"], item["address_base"], item["wire_address"], item["count"]))
        groups: List[Dict[str, Any]] = []
        for point in sorted_points:
            start = point["wire_address"]
            end = start + point["count"]
            if groups:
                current = groups[-1]
                compatible = current["function"] == point["function"] and current["unit"] == point["unit"] and current["address_base"] == point["address_base"]
                contiguous = start <= current["wire_address"] + current["count"]
                if compatible and contiguous:
                    current["points"].append(point)
                    group_end = max(current["wire_address"] + current["count"], end)
                    current["count"] = group_end - current["wire_address"]
                    continue
            groups.append({
                "dry_run": point["dry_run"],
                "function": point["function"],
                "unit": point["unit"],
                "address_base": point["address_base"],
                "wire_address": start,
                "count": point["count"],
                "points": [point],
            })
        return groups

    def _dry_run_values_for_point(self, point: Dict[str, Any]) -> List[Any]:
        if point["function"] in {"coil", "discrete"}:
            return [True if i % 2 == 0 else False for i in range(point["count"])]
        if point["datatype"] == "string":
            text = (point.get("name") or "AC500").upper().encode(point.get("string_encoding", "ascii"), errors="replace")
            text = text[: point["count"] * 2].ljust(point["count"] * 2, b" ")
            registers = []
            for idx in range(0, len(text), 2):
                registers.append(int.from_bytes(text[idx: idx + 2], byteorder="big", signed=False))
            return registers
        return list(range(100, 100 + point["count"]))

    def _normalize_address(self, address: int, address_base: str) -> tuple[int, int]:
        if address_base == "one":
            if address <= 0 or address > 65536:
                raise ConfigError("address must be between 1 and 65536 when address_base is one")
            return address, address - 1
        if address < 0 or address > 65535:
            raise ConfigError("address must be between 0 and 65535")
        return address, address

    def _normalize_address_base(self, value: Any) -> str:
        normalized = ADDRESS_BASE_ALIASES.get(str(value).strip().lower())
        if not normalized:
            raise ConfigError("address_base must be one of: zero, one, 0, 1")
        return normalized

    def _normalize_byte_order(self, value: Any) -> str:
        normalized = BYTE_ORDER_ALIASES.get(None if value is None else str(value).strip().lower())
        if not normalized:
            raise ConfigError("byte_order must be one of: big, little")
        return normalized

    def _normalize_word_order(self, value: Any) -> str:
        normalized = WORD_ORDER_ALIASES.get(None if value is None else str(value).strip().lower())
        if not normalized:
            raise ConfigError("word_order must be one of: big, little")
        return normalized

    def _normalize_datatype(self, function: str, datatype: Any = None, count: Any = None, strict_count: bool = False) -> str:
        default = "bool" if function in {"coil", "discrete"} else "uint16"
        raw = default if datatype is None else str(datatype).strip().lower()
        normalized = DATATYPE_ALIASES.get(raw)
        if not normalized:
            raise ConfigError(f"Unsupported datatype: {datatype}")
        if function in {"coil", "discrete"} and normalized not in BIT_DATATYPES:
            raise ConfigError(f"datatype {normalized} is not valid for function {function}")
        if function in {"holding", "input"} and normalized not in REGISTER_DATATYPES and normalized not in VARIABLE_COUNT_DATATYPES:
            raise ConfigError(f"datatype {normalized} is not valid for function {function}")
        if strict_count and count is not None and normalized not in VARIABLE_COUNT_DATATYPES and int(count) != self._datatype_word_count(normalized):
            raise ConfigError(f"datatype {normalized} requires count={self._datatype_word_count(normalized)}")
        if normalized in VARIABLE_COUNT_DATATYPES and count in (None, ""):
            raise ConfigError(f"datatype {normalized} requires explicit count")
        return normalized

    def _datatype_word_count(self, datatype: str) -> int:
        if datatype in REGISTER_DATATYPES:
            return REGISTER_DATATYPES[datatype]
        if datatype in BIT_DATATYPES:
            return BIT_DATATYPES[datatype]
        raise ConfigError(f"datatype {datatype} requires explicit count")

    def _registers_to_bytes(self, registers: List[int], byte_order: str, word_order: str) -> bytes:
        ordered = list(reversed(registers)) if word_order == "little" else list(registers)
        parts: List[bytes] = []
        for register in ordered:
            chunk = int(register & 0xFFFF).to_bytes(2, byteorder="big", signed=False)
            if byte_order == "little":
                chunk = bytes(reversed(chunk))
            parts.append(chunk)
        return b"".join(parts)

    def _decode_register_value(self, registers: List[int], point: Dict[str, Any]) -> Any:
        payload = self._registers_to_bytes([int(v) for v in registers], point["byte_order"], point["word_order"])
        datatype = point["datatype"]
        if datatype == "uint16":
            return int.from_bytes(payload, byteorder="big", signed=False)
        if datatype == "int16":
            return int.from_bytes(payload, byteorder="big", signed=True)
        if datatype == "uint32":
            return int.from_bytes(payload, byteorder="big", signed=False)
        if datatype == "int32":
            return int.from_bytes(payload, byteorder="big", signed=True)
        if datatype == "float32":
            return struct.unpack(">f", payload)[0]
        if datatype == "uint64":
            return int.from_bytes(payload, byteorder="big", signed=False)
        if datatype == "int64":
            return int.from_bytes(payload, byteorder="big", signed=True)
        if datatype == "float64":
            return struct.unpack(">d", payload)[0]
        if datatype == "string":
            text = payload.decode(point.get("string_encoding", "ascii"), errors="replace")
            return text.rstrip("\x00 ") if point.get("string_strip", True) else text
        raise ConfigError(f"Unsupported datatype: {datatype}")

    def _stringify(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

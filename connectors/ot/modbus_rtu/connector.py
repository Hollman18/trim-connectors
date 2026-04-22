from __future__ import annotations

import inspect
import math
import struct
import threading
import time
from typing import Any, Dict, List, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, ReadError, TransientConnectionError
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

PARITY_ALIASES = {
    "n": "N",
    "none": "N",
    "e": "E",
    "even": "E",
    "o": "O",
    "odd": "O",
    "m": "M",
    "mark": "M",
    "s": "S",
    "space": "S",
}

VALID_STOPBITS = {1, 2}
VALID_BYTESIZES = {5, 6, 7, 8}


class ModbusRtuConnector(BaseConnector):
    connector_id = "modbus_rtu"
    auth_type = "linked"
    category = "ot"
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
        self._client_lock = threading.Lock()

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        config = AuthManager.resolve_config(config or {})
        self.require(config, ["port"])

        port = str(config["port"]).strip()
        if not port:
            raise ConfigError("port must not be empty")

        unit = int(config.get("unit", 1))
        if unit < 0 or unit > 255:
            raise ConfigError("unit must be between 0 and 255")

        baudrate = int(config.get("baudrate", 9600))
        if baudrate <= 0 or baudrate > 10000000:
            raise ConfigError("baudrate must be between 1 and 10000000")

        bytesize = int(config.get("bytesize", 8))
        if bytesize not in VALID_BYTESIZES:
            raise ConfigError("bytesize must be one of: 5, 6, 7, 8")

        stopbits_raw = config.get("stopbits", 1)
        stopbits = int(float(stopbits_raw))
        if stopbits not in VALID_STOPBITS:
            raise ConfigError("stopbits must be 1 or 2")

        parity = self._normalize_parity(config.get("parity", "N"))

        timeout_seconds = float(config.get("timeout_seconds", self.timeout_seconds))
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ConfigError("timeout_seconds must be between 0 and 120")

        max_retries = int(config.get("max_retries", self.max_retries))
        if max_retries < 0 or max_retries > 10:
            raise ConfigError("max_retries must be between 0 and 10")

        address_base_raw = str(config.get("address_base", "zero")).strip().lower()
        address_base = ADDRESS_BASE_ALIASES.get(address_base_raw)
        if not address_base:
            raise ConfigError("address_base must be one of: zero, one, 0, 1")

        default_byte_order = self._normalize_byte_order(config.get("byte_order", "big"))
        default_word_order = self._normalize_word_order(config.get("word_order", "big"))
        profiles = self._validate_profiles(config.get("profiles", {}), address_base, unit)

        validated = dict(config)
        validated.update(
            {
                "port": port,
                "serial_url": port,
                "unit": unit,
                "baudrate": baudrate,
                "bytesize": bytesize,
                "parity": parity,
                "stopbits": stopbits,
                "vendor": str(config.get("vendor", "generic")),
                "timeout_seconds": timeout_seconds,
                "max_retries": max_retries,
                "source_type": str(config.get("source_type", "serial_rtu")),
                "dry_run": bool(config.get("dry_run", False)),
                "address_base": address_base,
                "byte_order": default_byte_order,
                "word_order": default_word_order,
                "strict": bool(config.get("strict", True)),
                "reconnect_on_timeout": bool(config.get("reconnect_on_timeout", True)),
                "profiles": profiles,
            }
        )
        return validated

    def _normalize_parity(self, parity: Any) -> str:
        raw = str(parity or "N").strip().lower()
        normalized = PARITY_ALIASES.get(raw)
        if not normalized:
            raise ConfigError("parity must be one of: N, E, O, M, S")
        return normalized

    def _validate_profiles(self, profiles: Any, default_address_base: str, default_unit: int) -> Dict[str, Any]:
        if profiles in (None, {}):
            return {}
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")

        validated_profiles: Dict[str, Any] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            profile_defaults = {
                "address_base": profile.get("address_base", default_address_base),
                "unit": profile.get("unit", default_unit),
                "byte_order": profile.get("byte_order", self._config.get("byte_order", "big")),
                "word_order": profile.get("word_order", self._config.get("word_order", "big")),
                "domain": profile.get("domain", "raw"),
            }
            points = profile.get("points")
            if not isinstance(points, list) or not points:
                raise ConfigError(f"profile {name} must define a non-empty points list")
            validated_profiles[str(name)] = {
                **profile,
                "name": str(name),
                "defaults": profile_defaults,
                "points": points,
            }
        return validated_profiles

    def _set_runtime_policy(self, timeout_seconds: float, max_retries: int) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_policy.max_retries = max_retries
        self.retry_policy.total_time_budget_seconds = max(timeout_seconds, 1.0)

    def _profile_summary(self) -> List[Dict[str, Any]]:
        profiles = self._config.get("profiles", {})
        summary: List[Dict[str, Any]] = []
        for name in sorted(profiles.keys()):
            profile = profiles[name]
            defaults = dict(profile.get("defaults", {}))
            summary.append({
                "name": name,
                "point_count": len(profile.get("points", [])),
                "domain": defaults.get("domain", "raw"),
                "unit": defaults.get("unit", self._config.get("unit", 1)),
                "address_base": defaults.get("address_base", self._config.get("address_base", "zero")),
            })
        return summary

    def _build_preflight_summary(self, mode: str) -> Dict[str, Any]:
        config = self._config or {}
        return {
            "mode": mode,
            "executed": True,
            "transport": "serial_rtu",
            "serial_port": config.get("port"),
            "serial_url": config.get("serial_url"),
            "unit": config.get("unit", 1),
            "baudrate": config.get("baudrate", 9600),
            "bytesize": config.get("bytesize", 8),
            "parity": config.get("parity", "N"),
            "stopbits": config.get("stopbits", 1),
            "strict": config.get("strict", True),
            "reconnect_on_timeout": config.get("reconnect_on_timeout", True),
            "address_base": config.get("address_base", "zero"),
            "default_byte_order": config.get("byte_order", "big"),
            "default_word_order": config.get("word_order", "big"),
            "timeout_seconds": config.get("timeout_seconds", self.timeout_seconds),
            "max_retries": config.get("max_retries", self.max_retries),
            "connected": bool(self.connected and self.client) if mode == "live" else bool(config.get("dry_run", False)),
            "profile_count": len(config.get("profiles", {})),
            "profiles_preview": self._profile_summary()[:5],
            "limitations": [
                "Modbus RTU does not expose register browse or automatic slave discovery here.",
                "Real validation still depends on bus wiring, serial parameters, slave ID and vendor map.",
            ],
        }

    def _single_query_trace(self, normalized: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "mode": "single",
            "requested": {
                "function": normalized["function"],
                "address": normalized["address"],
                "count": normalized["count"],
                "unit": normalized["unit"],
                "datatype": normalized["datatype"],
            },
            "effective": {
                "wire_address": normalized["wire_address"],
                "address_base": normalized["address_base"],
                "byte_order": normalized["byte_order"],
                "word_order": normalized["word_order"],
            },
        }

    def _points_query_trace(self, normalized: Dict[str, Any], groups: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "mode": "points",
            "profile": normalized.get("profile"),
            "point_names": [point["name"] for point in normalized["points"]],
            "request_groups": [
                {
                    "function": group["function"],
                    "unit": group["unit"],
                    "address_base": group["address_base"],
                    "wire_address_start": group["start"],
                    "wire_address_end": group["end"] - 1,
                    "count": group["count"],
                    "points": [point["name"] for point in group["points"]],
                }
                for group in groups
            ],
        }

    def _disconnect_client(self) -> None:
        client = self.client
        self.client = None
        self.connected = False
        if not client:
            return
        close_method = getattr(client, "close", None)
        if callable(close_method):
            try:
                close_method()
            except Exception:
                pass

    def disconnect(self) -> None:
        with self._client_lock:
            self._disconnect_client()

    def _build_client(self):
        from pymodbus.client import ModbusSerialClient

        client_kwargs = {
            "port": self._config["serial_url"],
            "timeout": self.timeout_seconds,
            "baudrate": self._config["baudrate"],
            "bytesize": self._config["bytesize"],
            "parity": self._config["parity"],
            "stopbits": self._config["stopbits"],
            "strict": self._config["strict"],
        }
        try:
            return ModbusSerialClient(**client_kwargs)
        except TypeError:
            client_kwargs.pop("strict", None)
            return ModbusSerialClient(**client_kwargs)

    def _attempt_connect(self) -> bool:
        self._disconnect_client()
        client = self._build_client()
        connected, retry_meta = self.with_retry(lambda: bool(client.connect()))
        if not connected:
            raise TransientConnectionError(
                "Unable to establish Modbus RTU serial connection",
                details={"retry": retry_meta},
            )
        self.client = client
        self.connected = True
        return True

    def connect(self, config: dict) -> bool:
        try:
            self._config = self._validate_config(config)
            self._set_runtime_policy(self._config["timeout_seconds"], self._config["max_retries"])
            self.source(
                host=self._config["port"],
                source_type=self._config["source_type"],
                vendor=self._config["vendor"],
                extra={
                    "port": self._config["port"],
                    "serial_url": self._config["serial_url"],
                    "unit": self._config["unit"],
                    "baudrate": self._config["baudrate"],
                    "bytesize": self._config["bytesize"],
                    "parity": self._config["parity"],
                    "stopbits": self._config["stopbits"],
                    "address_base": self._config["address_base"],
                },
            )
            if self._config["dry_run"]:
                self.connected = True
                self.client = None
                return True
            with self._client_lock:
                return self._attempt_connect()
        except Exception as exc:
            log_event("error", "modbus_rtu.connect_failed", connector=self.connector_id, error=str(exc), source=self._last_source)
            with self._client_lock:
                self._disconnect_client()
            return False

    def _normalize_address(self, address: int, address_base: str) -> tuple[int, int]:
        if address_base == "one":
            if address <= 0 or address > 65536:
                raise ConfigError("address must be between 1 and 65536 when address_base is one")
            return address, address - 1
        if address < 0 or address > 65535:
            raise ConfigError("address must be between 0 and 65535")
        return address, address

    def _normalize_byte_order(self, byte_order: Any) -> str:
        normalized = BYTE_ORDER_ALIASES.get(None if byte_order is None else str(byte_order).strip().lower())
        if not normalized:
            raise ConfigError("byte_order must be one of: big, little")
        return normalized

    def _normalize_word_order(self, word_order: Any) -> str:
        normalized = WORD_ORDER_ALIASES.get(None if word_order is None else str(word_order).strip().lower())
        if not normalized:
            raise ConfigError("word_order must be one of: big, little")
        return normalized

    def _normalize_domain(self, value: Any) -> str:
        domain = str(value or "raw").strip().lower()
        if domain not in {"production", "maintenance", "energy", "quality", "raw"}:
            raise ConfigError("domain must be one of: raw, production, maintenance, energy, quality")
        return domain

    def _normalize_string_encoding(self, value: Any) -> str:
        encoding = str(value or "ascii").strip().lower()
        if encoding not in {"ascii", "utf-8", "latin-1"}:
            raise ConfigError("string_encoding must be one of: ascii, utf-8, latin-1")
        return encoding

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
        if normalized in VARIABLE_COUNT_DATATYPES:
            if count is None:
                raise ConfigError(f"datatype {normalized} requires explicit count")
            expected_count = int(count)
        else:
            expected_count = self._datatype_word_count(normalized)
        if strict_count and count is not None and int(count) != expected_count:
            raise ConfigError(f"datatype {normalized} requires count={expected_count}")
        return normalized

    def _datatype_word_count(self, datatype: str) -> int:
        if datatype in REGISTER_DATATYPES:
            return REGISTER_DATATYPES[datatype]
        if datatype in BIT_DATATYPES:
            return BIT_DATATYPES[datatype]
        if datatype in VARIABLE_COUNT_DATATYPES:
            raise ConfigError(f"datatype {datatype} requires explicit count")
        raise ConfigError(f"Unsupported datatype: {datatype}")

    def _normalize_flags(self, flags: Any) -> List[Dict[str, Any]]:
        if flags in (None, {}, []):
            return []

        normalized: List[Dict[str, Any]] = []
        if isinstance(flags, dict):
            items = [{"name": name, "mask": mask} for name, mask in flags.items()]
        elif isinstance(flags, list):
            items = flags
        else:
            raise ConfigError("flags must be an object or list")

        for index, item in enumerate(items):
            if isinstance(item, dict):
                name = str(item.get("name", "")).strip()
                if not name:
                    raise ConfigError(f"flag at index {index} requires name")
                if "mask" in item:
                    mask_value = int(item["mask"])
                elif "bit" in item:
                    bit = int(item["bit"])
                    if bit < 0 or bit > 63:
                        raise ConfigError("flag bit must be between 0 and 63")
                    mask_value = 1 << bit
                else:
                    raise ConfigError(f"flag {name} requires mask or bit")
            else:
                raise ConfigError("flag entries must be objects")

            if mask_value <= 0:
                raise ConfigError("flag mask must be a positive integer")
            normalized.append({"name": name, "mask": mask_value})
        return normalized

    def _normalize_bitmask(self, value: Any) -> int | None:
        if value in (None, ""):
            return None
        mask = int(value)
        if mask <= 0:
            raise ConfigError("bitmask must be a positive integer")
        return mask

    def _validate_single_read_query(self, query: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
        function = str(query.get("function", "holding")).strip().lower()
        if function not in self.SUPPORTED_FUNCTIONS:
            raise ConfigError(f"Unsupported Modbus function: {function}")

        address_base_raw = str(query.get("address_base", self._config.get("address_base", source.get("address_base", "zero")))).strip().lower()
        address_base = ADDRESS_BASE_ALIASES.get(address_base_raw)
        if not address_base:
            raise ConfigError("address_base must be one of: zero, one, 0, 1")

        requested_address, wire_address = self._normalize_address(int(query.get("address", 0)), address_base)
        datatype_explicit = "datatype" in query and query.get("datatype") not in (None, "")
        datatype = self._normalize_datatype(
            function,
            query.get("datatype"),
            query.get("count") if "count" in query else None,
            strict_count=datatype_explicit,
        )
        count = int(query.get("count", self._datatype_word_count(datatype))) if datatype not in VARIABLE_COUNT_DATATYPES else int(query["count"])

        max_count = self.COUNT_LIMITS[function]
        if count <= 0 or count > max_count:
            raise ConfigError(f"count must be between 1 and {max_count} for function {function}")

        unit = int(query.get("unit", source.get("unit", self._config.get("unit", 1))))
        if unit < 0 or unit > 255:
            raise ConfigError("unit must be between 0 and 255")

        domain = self._normalize_domain(query.get("domain", "raw"))
        engineering_unit = query.get("engineering_unit", query.get("measurement_unit", query.get("unit_label", query.get("unit_of_measure"))))
        flags = self._normalize_flags(query.get("flags"))
        bitmask = self._normalize_bitmask(query.get("bitmask"))
        if datatype in {"bool", "string"} and (bitmask is not None or flags):
            raise ConfigError(f"bitmask/flags are not supported for datatype {datatype}")

        return {
            "mode": "single",
            "function": function,
            "address": requested_address,
            "wire_address": wire_address,
            "address_base": address_base,
            "count": count,
            "unit": unit,
            "datatype": datatype,
            "byte_order": self._normalize_byte_order(query.get("byte_order", self._config.get("byte_order", "big"))),
            "word_order": self._normalize_word_order(query.get("word_order", self._config.get("word_order", "big"))),
            "scale": float(query.get("scale", 1.0)),
            "offset": float(query.get("offset", 0.0)),
            "engineering_unit": None if engineering_unit in (None, "") else str(engineering_unit),
            "name": str(query.get("name", f"{function}_{requested_address}")),
            "domain": domain,
            "dry_run": bool(query.get("dry_run", False)),
            "string_encoding": self._normalize_string_encoding(query.get("string_encoding", "ascii")),
            "string_strip": bool(query.get("string_strip", True)),
            "bitmask": bitmask,
            "flags": flags,
        }

    def _normalize_point(self, point: Dict[str, Any], defaults: Dict[str, Any], index: int) -> Dict[str, Any]:
        if not isinstance(point, dict):
            raise ConfigError(f"point at index {index} must be an object")
        merged = {**defaults, **point}
        if "address" not in merged:
            raise ConfigError(f"point at index {index} requires address")
        if "function" not in merged:
            raise ConfigError(f"point at index {index} requires function")

        normalized = self._validate_single_read_query(merged, self._last_source or self.source())
        normalized.update(
            {
                "name": str(merged.get("name", point.get("name", f"point_{index}"))),
                "point_index": index,
            }
        )
        return normalized

    def _validate_points_query(self, query: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
        profile_name = query.get("profile")
        profile = None
        profile_defaults: Dict[str, Any] = {}
        profile_points: List[Dict[str, Any]] = []
        if profile_name is not None:
            profile = self._config.get("profiles", {}).get(str(profile_name))
            if not profile:
                raise ConfigError(f"Unknown profile: {profile_name}")
            profile_defaults = dict(profile.get("defaults", {}))
            profile_points = list(profile.get("points", []))

        query_defaults = {
            "address_base": query.get("address_base", profile_defaults.get("address_base", self._config.get("address_base", source.get("address_base", "zero")))),
            "unit": query.get("unit", profile_defaults.get("unit", self._config.get("unit", source.get("unit", 1)))),
            "byte_order": query.get("byte_order", profile_defaults.get("byte_order", self._config.get("byte_order", "big"))),
            "word_order": query.get("word_order", profile_defaults.get("word_order", self._config.get("word_order", "big"))),
            "domain": query.get("domain", profile_defaults.get("domain", "raw")),
            "string_encoding": query.get("string_encoding", profile_defaults.get("string_encoding", "ascii")),
            "string_strip": query.get("string_strip", profile_defaults.get("string_strip", True)),
        }

        points = query.get("points", profile_points)
        if not isinstance(points, list) or not points:
            raise ConfigError("points must be a non-empty list when using points/profile mode")

        normalized_points = [self._normalize_point(point, query_defaults, index) for index, point in enumerate(points)]
        return {
            "mode": "points",
            "profile": None if profile is None else profile["name"],
            "dry_run": bool(query.get("dry_run", False)),
            "points": normalized_points,
        }

    def _validate_query(self, query: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
        if query.get("points") is not None or query.get("profile") is not None:
            return self._validate_points_query(query, source)
        return self._validate_single_read_query(query, source)

    def _request_kwargs(self, method, address: int, count: int, unit: int) -> Dict[str, Any]:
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

    def _extract_values(self, function: str, result: Any, requested_count: int) -> List[Any]:
        if hasattr(result, "registers") and result.registers is not None:
            values = list(result.registers)
        elif hasattr(result, "bits") and result.bits is not None:
            values = list(result.bits)
        else:
            raise ReadError("Modbus response has no registers/bits payload")

        if function in {"coil", "discrete"}:
            values = values[:requested_count]

        if len(values) < requested_count:
            raise ReadError(
                f"Modbus response shorter than requested count: expected {requested_count}, got {len(values)}"
            )
        return values[:requested_count]

    def _response_error_details(self, result: Any) -> Dict[str, Any]:
        details: Dict[str, Any] = {"response_type": result.__class__.__name__}
        for attr in ("exception_code", "function_code"):
            value = getattr(result, attr, None)
            if value is not None:
                details[attr] = value
        return details

    def _execute_read(self, function: str, address: int, count: int, unit: int) -> tuple[Any, Dict[str, Any]]:
        if not self.connected or not self.client:
            raise TransientConnectionError("Not connected")

        method_name = self.SUPPORTED_FUNCTIONS[function]
        method = getattr(self.client, method_name, None)
        if not callable(method):
            raise ReadError(f"Modbus client does not support {method_name}")
        kwargs = self._request_kwargs(method, address, count, unit)
        return method(**kwargs), {
            "attempts": 1,
            "retried": False,
            "elapsed_seconds": 0.0,
        }

    def _ensure_connection_for_read(self) -> None:
        if self._config.get("dry_run"):
            return
        if self.connected and self.client:
            return
        with self._client_lock:
            self._attempt_connect()

    def _read_live_block(self, function: str, address: int, count: int, unit: int) -> tuple[List[Any], Dict[str, Any], str]:
        self._ensure_connection_for_read()
        with self._client_lock:
            try:
                result, retry_meta = self._execute_read(function, address, count, unit)
            except Exception as exc:
                if not (self._config.get("reconnect_on_timeout", True) and is_transient_exception(exc)):
                    raise
                self._disconnect_client()
                self._attempt_connect()
                result, retry_meta = self._execute_read(function, address, count, unit)
                retry_meta = {
                    **retry_meta,
                    "attempts": retry_meta.get("attempts", 1) + 1,
                    "retried": True,
                }

        if getattr(result, "isError", lambda: False)():
            raise ReadError(
                "Modbus read returned protocol exception",
                details=self._response_error_details(result),
            )

        values = self._extract_values(function, result, count)
        return values, retry_meta, result.__class__.__name__

    def _apply_word_order(self, registers: List[int], word_order: str) -> List[int]:
        if word_order == "little":
            return list(reversed(registers))
        return list(registers)

    def _registers_to_bytes(self, registers: List[int], byte_order: str, word_order: str) -> bytes:
        ordered = self._apply_word_order(registers, word_order)
        parts: List[bytes] = []
        for register in ordered:
            value = int(register) & 0xFFFF
            chunk = value.to_bytes(2, byteorder="big", signed=False)
            if byte_order == "little":
                chunk = bytes(reversed(chunk))
            parts.append(chunk)
        return b"".join(parts)

    def _decode_string_value(self, registers: List[int], byte_order: str, word_order: str, encoding: str, strip_text: bool) -> str:
        payload = self._registers_to_bytes(registers, byte_order, word_order)
        text = payload.decode(encoding, errors="replace")
        if strip_text:
            text = text.rstrip("\x00 ")
        return text

    def _decode_register_value(self, registers: List[int], datatype: str, byte_order: str, word_order: str, string_encoding: str = "ascii", string_strip: bool = True) -> Any:
        payload = self._registers_to_bytes(registers, byte_order, word_order)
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
            return self._decode_string_value(registers, byte_order, word_order, string_encoding, string_strip)
        raise ConfigError(f"Unsupported register datatype: {datatype}")

    def _is_finite_number(self, value: Any) -> bool:
        return isinstance(value, (int, float)) and math.isfinite(float(value))

    def _apply_flag_metadata(self, point: Dict[str, Any], decoded: Any, record: Dict[str, Any]) -> None:
        if not isinstance(decoded, int) or isinstance(decoded, bool):
            return

        bitmask = point.get("bitmask")
        if bitmask is not None:
            record["bitmask"] = bitmask
            record["masked_value"] = decoded & bitmask
            record["mask_match"] = bool(decoded & bitmask)

        flags = point.get("flags") or []
        if not flags:
            return
        flag_map = {flag["name"]: bool(decoded & int(flag["mask"])) for flag in flags}
        record["flags"] = flag_map
        record["active_flags"] = [name for name, active in flag_map.items() if active]

    def _decode_point(self, point: Dict[str, Any], raw_values: List[Any]) -> Tuple[Any, Any, str]:
        datatype = point["datatype"]
        if datatype == "bool":
            raw = bool(raw_values[0])
            decoded = raw
        else:
            registers = [int(v) for v in raw_values]
            raw = list(registers)
            decoded = self._decode_register_value(
                registers,
                datatype,
                point["byte_order"],
                point["word_order"],
                point.get("string_encoding", "ascii"),
                point.get("string_strip", True),
            )
            if isinstance(decoded, (int, float)) and not isinstance(decoded, bool):
                if point["scale"] != 1.0 or point["offset"] != 0.0:
                    decoded = (decoded * point["scale"]) + point["offset"]
                if not self._is_finite_number(decoded):
                    raise ReadError("Decoded numeric value is not finite")
        return raw, decoded, "good"

    def _group_points(self, points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        sorted_points = sorted(
            points,
            key=lambda p: (p["function"], p["unit"], p["address_base"], p["wire_address"], p["count"]),
        )
        groups: List[Dict[str, Any]] = []
        for point in sorted_points:
            start = point["wire_address"]
            end = start + point["count"]
            if groups:
                current = groups[-1]
                contiguous = start <= current["end"]
                compatible = (
                    current["function"] == point["function"]
                    and current["unit"] == point["unit"]
                    and current["address_base"] == point["address_base"]
                )
                if compatible and contiguous:
                    current["points"].append(point)
                    current["end"] = max(current["end"], end)
                    current["count"] = current["end"] - current["start"]
                    continue
            groups.append(
                {
                    "function": point["function"],
                    "unit": point["unit"],
                    "address_base": point["address_base"],
                    "start": start,
                    "end": end,
                    "count": point["count"],
                    "points": [point],
                }
            )
        return groups

    def _slice_group_values(self, group_values: List[Any], group_start: int, point: Dict[str, Any]) -> List[Any]:
        offset = point["wire_address"] - group_start
        return group_values[offset: offset + point["count"]]

    def _record_from_point(self, point: Dict[str, Any], raw_value: Any, decoded_value: Any, quality: str) -> Dict[str, Any]:
        record = {
            "name": point["name"],
            "address": point["address"],
            "wire_address": point["wire_address"],
            "value": decoded_value,
            "raw": raw_value,
            "decoded": decoded_value,
            "quality": quality,
            "unit": point["unit"],
            "function": point["function"],
            "datatype": point["datatype"],
            "scale": point["scale"],
            "offset": point["offset"],
            "byte_order": point["byte_order"],
            "word_order": point["word_order"],
            "domain": point["domain"],
        }
        if point.get("engineering_unit"):
            record["engineering_unit"] = point["engineering_unit"]
        if point["datatype"] == "string":
            record["string_encoding"] = point.get("string_encoding", "ascii")
        self._apply_flag_metadata(point, decoded_value, record)
        return record

    def _normalize_block_records(self, point: Dict[str, Any], values: List[Any], quality: str) -> List[dict]:
        records: List[dict] = []
        for index, value in enumerate(values):
            address = point["address"] + index
            wire_address = point["wire_address"] + index
            records.append(
                {
                    "address": address,
                    "wire_address": wire_address,
                    "value": value,
                    "raw": value,
                    "decoded": value,
                    "quality": quality,
                    "unit": point["unit"],
                    "function": point["function"],
                    "datatype": point["datatype"] if point["count"] == 1 else "block",
                    "domain": point["domain"],
                }
            )
        return records

    def _dry_run_values(self, function: str, count: int) -> List[Any]:
        if function in {"coil", "discrete"}:
            return [True if i % 2 == 0 else False for i in range(count)]
        return list(range(100, 100 + count))

    def _dry_run_values_for_point(self, point: Dict[str, Any]) -> List[Any]:
        datatype = point.get("datatype")
        count = int(point["count"])
        if datatype == "string":
            text = (point.get("name") or "SIM").upper()
            raw_bytes = text.encode(point.get("string_encoding", "ascii"), errors="replace")
            raw_bytes = raw_bytes[: count * 2].ljust(count * 2, b" ")
            registers: List[int] = []
            for index in range(0, len(raw_bytes), 2):
                registers.append(int.from_bytes(raw_bytes[index:index + 2], byteorder="big", signed=False))
            return registers
        return self._dry_run_values(point["function"], count)

    def _transport_metadata(self, source: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "serial_port": source.get("port", self._config.get("port")),
            "serial_url": source.get("serial_url", self._config.get("serial_url")),
            "baudrate": source.get("baudrate", self._config.get("baudrate")),
            "bytesize": source.get("bytesize", self._config.get("bytesize")),
            "parity": source.get("parity", self._config.get("parity")),
            "stopbits": source.get("stopbits", self._config.get("stopbits")),
        }

    def _read_single(self, normalized: Dict[str, Any], source: Dict[str, Any]) -> dict:
        metadata = {
            "count": normalized["count"],
            "function": normalized["function"],
            "unit": normalized["unit"],
            "address_base": normalized["address_base"],
            "wire_address": normalized["wire_address"],
            "datatype": normalized["datatype"],
            "byte_order": normalized["byte_order"],
            "word_order": normalized["word_order"],
            "scale": normalized["scale"],
            "offset": normalized["offset"],
            **self._transport_metadata(source),
        }
        if normalized.get("engineering_unit"):
            metadata["engineering_unit"] = normalized["engineering_unit"]
        if normalized.get("bitmask") is not None:
            metadata["bitmask"] = normalized["bitmask"]
        if normalized.get("flags"):
            metadata["flags"] = [dict(flag) for flag in normalized["flags"]]
        if normalized["datatype"] == "string":
            metadata["string_encoding"] = normalized.get("string_encoding", "ascii")
            metadata["string_strip"] = normalized.get("string_strip", True)

        if normalized["dry_run"]:
            values = self._dry_run_values_for_point(normalized)
            quality = "simulated"
            retry_meta = {"attempts": 1, "retried": False, "elapsed_seconds": 0.0, "mode": "dry_run"}
            response_type = "DryRunResponse"
        else:
            values, retry_meta, response_type = self._read_live_block(
                normalized["function"],
                normalized["wire_address"],
                normalized["count"],
                normalized["unit"],
            )
            quality = "good"

        if normalized["datatype"] != "string" and normalized["count"] == self._datatype_word_count(normalized["datatype"]):
            raw_value, decoded_value, record_quality = self._decode_point(normalized, values)
            records = [self._record_from_point(normalized, raw_value, decoded_value, quality if quality == "simulated" else record_quality)]
        elif normalized["datatype"] == "string":
            raw_value, decoded_value, record_quality = self._decode_point(normalized, values)
            records = [self._record_from_point(normalized, raw_value, decoded_value, quality if quality == "simulated" else record_quality)]
        else:
            records = self._normalize_block_records(normalized, values, quality)

        return self.ok(
            source,
            normalized["domain"],
            records,
            {
                **metadata,
                **retry_meta,
                "response_type": response_type,
                "record_mode": "decoded_point" if len(records) == 1 else "block",
                "record_count": len(records),
                "query_trace": self._single_query_trace(normalized),
                "preflight_summary": self._build_preflight_summary("dry_run" if normalized["dry_run"] else "live"),
            },
        )

    def _read_points(self, normalized: Dict[str, Any], source: Dict[str, Any]) -> dict:
        records: List[dict] = []
        groups = self._group_points(normalized["points"])
        total_attempts = 0
        retried = False
        response_types: List[str] = []
        for group in groups:
            if normalized["dry_run"]:
                values = self._dry_run_values(group["function"], group["count"])
                retry_meta = {"attempts": 1, "retried": False, "elapsed_seconds": 0.0}
                response_type = "DryRunResponse"
                quality = "simulated"
                if all(point["datatype"] == "string" for point in group["points"]):
                    values = [0] * group["count"]
                    for point in group["points"]:
                        point_values = self._dry_run_values_for_point(point)
                        offset = point["wire_address"] - group["start"]
                        values[offset: offset + point["count"]] = point_values
            else:
                values, retry_meta, response_type = self._read_live_block(
                    group["function"],
                    group["start"],
                    group["count"],
                    group["unit"],
                )
                quality = "good"
            total_attempts += int(retry_meta.get("attempts", 1))
            retried = retried or bool(retry_meta.get("retried", False))
            response_types.append(response_type)
            for point in group["points"]:
                raw_slice = self._slice_group_values(values, group["start"], point)
                raw_value, decoded_value, record_quality = self._decode_point(point, raw_slice)
                point_quality = quality if quality == "simulated" else record_quality
                records.append(self._record_from_point(point, raw_value, decoded_value, point_quality))

        records.sort(key=lambda r: (r["unit"], r["function"], r["wire_address"], r.get("name", "")))
        domain = records[0]["domain"] if records and all(r["domain"] == records[0]["domain"] for r in records) else "raw"
        metadata = {
            "mode": "dry_run" if normalized["dry_run"] else "live",
            "read_mode": "points",
            "profile": normalized.get("profile"),
            "point_count": len(normalized["points"]),
            "grouped_requests": len(groups),
            "attempts": total_attempts,
            "retried": retried,
            "response_types": sorted(set(response_types)),
            "record_count": len(records),
            "query_trace": self._points_query_trace(normalized, groups),
            "preflight_summary": self._build_preflight_summary("dry_run" if normalized["dry_run"] else "live"),
            **self._transport_metadata(source),
        }
        return self.ok(source, domain, records, metadata)

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._config.get("port", "unknown"), source_type="serial_rtu", vendor=self._config.get("vendor", "generic"))
        try:
            normalized = self._validate_query(query, source)
            payload = self._read_points(normalized, source) if normalized["mode"] == "points" else self._read_single(normalized, source)
            payload["elapsed_seconds"] = round(float(time.time() - start), 3)
            log_event(
                "info",
                "modbus_rtu.read_ok",
                connector=self.connector_id,
                source=source,
                mode=normalized["mode"],
                function=normalized.get("function"),
                address=normalized.get("address"),
                count=normalized.get("count"),
                point_count=len(normalized.get("points", [])),
                elapsed_seconds=payload["elapsed_seconds"],
            )
            return payload
        except Exception as exc:
            code = getattr(exc, "code", "exception")
            details = getattr(exc, "details", None) or {}
            log_event(
                "error",
                "modbus_rtu.read_failed",
                connector=self.connector_id,
                source=source,
                error=str(exc),
                code=code,
                details=details,
            )
            return self.fail(source, str(exc), time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._config.get("port", "unknown"), source_type="serial_rtu", vendor=self._config.get("vendor", "generic"))
        try:
            if self.connected or self._config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured" if self._config.get("dry_run") else "connected",
                        "connector": self.connector_id,
                        "serial_port": source.get("port"),
                        "unit": source.get("unit", self._config.get("unit")),
                    }],
                    {
                        "mode": "dry_run" if self._config.get("dry_run") else "live",
                        "profiles": sorted(self._config.get("profiles", {}).keys()),
                        "profile_summaries": self._profile_summary(),
                        "default_byte_order": self._config.get("byte_order", "big"),
                        "default_word_order": self._config.get("word_order", "big"),
                        "preflight_summary": self._build_preflight_summary("dry_run" if self._config.get("dry_run") else "live"),
                        **self._transport_metadata(source),
                    },
                    time.time() - start,
                )
            return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "exception"))

    def discover(self) -> list:
        unit = self._config.get("unit", 1)
        register_types = ["uint16", "int16", "uint32", "int32", "float32", "uint64", "int64", "float64", "string"]
        return [
            {
                "type": "transport",
                "mode": "serial_rtu",
                "serial_port": self._config.get("port"),
                "baudrate": self._config.get("baudrate", 9600),
                "bytesize": self._config.get("bytesize", 8),
                "parity": self._config.get("parity", "N"),
                "stopbits": self._config.get("stopbits", 1),
                "note": "Primary path is a local serial endpoint such as /dev/ttyUSB0, /dev/ttyS0 or COMx. A serial-over-IP URL may work if the runtime serial stack supports it.",
            },
            {
                "type": "holding_registers",
                "function": "holding",
                "unit": unit,
                "suggested_start": 0,
                "suggested_count": 10,
                "max_count": self.COUNT_LIMITS["holding"],
                "supported_datatypes": register_types,
                "note": "Typical for writable process values, setpoints, counters and totals.",
            },
            {
                "type": "input_registers",
                "function": "input",
                "unit": unit,
                "suggested_start": 0,
                "suggested_count": 10,
                "max_count": self.COUNT_LIMITS["input"],
                "supported_datatypes": register_types,
                "note": "Typical for read-only measurements such as energy or analog inputs.",
            },
            {
                "type": "coils",
                "function": "coil",
                "unit": unit,
                "suggested_start": 0,
                "suggested_count": 16,
                "max_count": self.COUNT_LIMITS["coil"],
                "supported_datatypes": ["bool"],
                "note": "Typical for commands, run/stop bits and actuator states.",
            },
            {
                "type": "discrete_inputs",
                "function": "discrete",
                "unit": unit,
                "suggested_start": 0,
                "suggested_count": 16,
                "max_count": self.COUNT_LIMITS["discrete"],
                "supported_datatypes": ["bool"],
                "note": "Typical for alarms, permissives and digital feedback.",
            },
            {
                "type": "profiles",
                "available_profiles": sorted(self._config.get("profiles", {}).keys()),
                "profile_summaries": self._profile_summary(),
                "note": "Profiles provide validated named point lists but still depend on a known vendor register map.",
            },
            {
                "type": "preflight",
                "summary": self._build_preflight_summary("dry_run" if self._config.get("dry_run") else "live"),
            },
            {
                "type": "decode_features",
                "numeric_masking": True,
                "string_encodings": ["ascii", "utf-8", "latin-1"],
                "address_base_modes": ["zero", "one"],
                "note": "Numeric records can expose bitmask/flags metadata; strings require explicit count because Modbus maps are vendor-defined.",
            },
            {
                "type": "limitations",
                "note": "Modbus RTU does not expose a native browse/register-map discovery API. Real discovery still depends on vendor documentation, known slave IDs, serial parameters and a validated register map.",
            },
        ]


ModbusRTUConnector = ModbusRtuConnector

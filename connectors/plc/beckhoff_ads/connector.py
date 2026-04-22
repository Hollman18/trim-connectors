from __future__ import annotations

import csv
import importlib
import json
import os
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import (
    AuthError,
    ConfigError,
    ConnectorError,
    DiscoverError,
    PermanentConnectionError,
    ReadError,
    TransientConnectionError,
)
from core.logging import log_event


DOMAIN_VALUES = {"raw", "production", "maintenance", "energy", "quality"}


class BeckhoffAdsConnector(BaseConnector):
    """Beckhoff ADS / TwinCAT connector over pyads.

    Scope intentionally covered locally:
    - TwinCAT ADS session setup through pyads/adslib
    - optional local route setup hints and pyads-assisted route calls
    - symbol reads by name
    - optional raw ADS reads by index group / index offset when datatype is known
    - discovery through get_all_symbols() when the runtime exposes symbol metadata
    - optional offline symbol catalog from CSV/JSON for dry-run and alias resolution

    Environment-dependent on purpose:
    - real ADS routes in both directions
    - reachable Beckhoff IPC / PLC / TwinCAT runtime
    - real AMS Net IDs, target IPs, symbols and permissions
    """

    connector_id = "beckhoff_ads"
    auth_type = "credentials"
    category = "plc"
    timeout_seconds = 10
    max_retries = 2

    DEFAULT_AMS_PORT = 851
    DEFAULT_DISCOVER_LIMIT = 50
    DEFAULT_SYMBOL_FETCH_LIMIT = 250
    VALID_OPERATIONS = {"read", "state", "device_info", "raw"}
    CATALOG_FORMATS = {"auto", "csv", "json"}
    DATATYPE_ALIASES = {
        "BOOL": "PLCTYPE_BOOL",
        "BYTE": "PLCTYPE_BYTE",
        "WORD": "PLCTYPE_WORD",
        "DWORD": "PLCTYPE_DWORD",
        "SINT": "PLCTYPE_SINT",
        "USINT": "PLCTYPE_USINT",
        "INT": "PLCTYPE_INT",
        "UINT": "PLCTYPE_UINT",
        "DINT": "PLCTYPE_DINT",
        "UDINT": "PLCTYPE_UDINT",
        "LINT": "PLCTYPE_LINT",
        "ULINT": "PLCTYPE_ULINT",
        "REAL": "PLCTYPE_REAL",
        "LREAL": "PLCTYPE_LREAL",
        "STRING": "PLCTYPE_STRING",
        "WSTRING": "PLCTYPE_WSTRING",
    }

    client_factory = None
    pyads_module = None

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._catalog: List[Dict[str, Any]] = []
        self._catalog_index: Dict[str, Dict[str, Any]] = {}
        self._dry_run = False
        self._runtime_meta: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        start = time.time()
        self.disconnect()
        try:
            normalized = self._normalize_config(config)
            self.config = normalized
            self._dry_run = bool(normalized.get("dry_run", False))
            self._catalog, self._catalog_index = self._load_symbol_catalog(normalized)
            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            source = self.source(
                host=normalized["host"],
                source_type="plc",
                vendor="beckhoff",
                extra={
                    "transport": "ads",
                    "ams_net_id": normalized["ams_net_id"],
                    "ams_port": normalized["ams_port"],
                },
            )
            log_event(
                "info",
                "beckhoff_ads.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )

            if self._dry_run:
                self.connected = True
                self.client = None
                self._runtime_meta = {
                    "mode": "dry_run",
                    "catalog_records": len(self._catalog),
                    "elapsed_seconds": round(time.time() - start, 3),
                }
                return True

            pyads = self._get_pyads()
            client = self._create_client(pyads, normalized)

            if normalized.get("set_local_ams_net_id"):
                self._set_local_ams_address(pyads, normalized["local_ams_net_id"])

            if normalized.get("ensure_local_route"):
                self._ensure_local_route(pyads, normalized)

            if normalized.get("ensure_remote_route"):
                self._ensure_remote_route(pyads, normalized)

            if hasattr(client, "set_timeout"):
                try:
                    client.set_timeout(int(float(normalized["timeout_seconds"]) * 1000))
                except Exception:
                    pass

            _, retry_meta = self.with_retry(lambda: client.open() or True)
            self.client = client
            self.connected = True
            self._runtime_meta = {
                "mode": "live",
                "retry": retry_meta,
                "catalog_records": len(self._catalog),
                "elapsed_seconds": round(time.time() - start, 3),
            }

            if normalized.get("preflight_on_connect", True):
                state = self._safe_read_state(client)
                device_info = self._safe_read_device_info(client)
                log_event(
                    "info",
                    "beckhoff_ads.connect.preflight_ok",
                    connector=self.connector_id,
                    state=state,
                    device_info=device_info,
                )

            return True
        except Exception as exc:
            log_event(
                "error",
                "beckhoff_ads.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self._catalog = []
            self._catalog_index = {}
            self._runtime_meta = {
                "mode": "failed",
                "elapsed_seconds": round(time.time() - start, 3),
                "last_error": str(exc),
            }
            return False

    def disconnect(self) -> None:
        client = self.client
        if client is not None and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass
        self.config = {}
        self._catalog = []
        self._catalog_index = {}
        self._dry_run = False
        self._runtime_meta = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="beckhoff")
        try:
            effective = self._normalize_query(query)
            if effective["operation"] == "state":
                return self._read_state_payload(source, effective, start)
            if effective["operation"] == "device_info":
                return self._read_device_info_payload(source, effective, start)

            requested = self._resolve_requested_items(effective)
            if not requested:
                raise ReadError("At least one symbol/raw target is required")

            if effective.get("dry_run") or self._dry_run:
                records = [self._dry_run_record(item, position=index + 1) for index, item in enumerate(requested)]
                metadata = {
                    "mode": "dry_run",
                    "operation": effective["operation"],
                    "requested": len(records),
                    "catalog_records": len(self._catalog),
                    "session": self._session_summary(),
                    "addressing": self._query_trace(requested),
                }
                if effective.get("profile"):
                    metadata["profile"] = effective["profile"]
                return self.ok(source, str(effective.get("domain", "raw")), records, metadata, time.time() - start)

            self._ensure_connected()
            records: List[Dict[str, Any]] = []
            errors: List[Dict[str, Any]] = []
            for item in requested:
                try:
                    if item.get("kind") == "raw":
                        records.append(self._read_raw_item(item))
                    else:
                        records.append(self._read_symbol_item(item))
                except Exception as exc:
                    errors.append({
                        "target": item.get("symbol") or item.get("name") or item.get("target") or item.get("index_group"),
                        "code": self._error_payload(exc)["code"],
                        "message": str(exc),
                        "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {},
                    })

            metadata = {
                "mode": "live",
                "operation": effective["operation"],
                "requested": len(requested),
                "succeeded": len(records),
                "failed": len(errors),
                "catalog_records": len(self._catalog),
                "session": self._session_summary(),
                "addressing": self._query_trace(requested),
            }
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            elapsed = time.time() - start
            if records and errors:
                return self.partial(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    metadata,
                    elapsed,
                    error={"code": "partial_read", "message": "Some ADS targets could not be read", "details": {"errors": errors}},
                )
            if errors:
                first = errors[0]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"errors": errors})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "beckhoff_ads.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="beckhoff")
        try:
            if self._dry_run:
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config.get("host"),
                        "ams_net_id": self.config.get("ams_net_id"),
                        "ams_port": self.config.get("ams_port"),
                        "catalog_records": len(self._catalog),
                    }],
                    {
                        "mode": "dry_run",
                        "route": self._route_summary(self.config),
                        "session": self._session_summary(),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            state = self._safe_read_state(self.client)
            device_info = self._safe_read_device_info(self.client)
            symbol_count = None
            if hasattr(self.client, "get_all_symbols"):
                try:
                    symbol_count = len(list(self.client.get_all_symbols() or []))
                except Exception:
                    symbol_count = None
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self.config.get("host"),
                    "ams_net_id": self.config.get("ams_net_id"),
                    "ams_port": self.config.get("ams_port"),
                    "ads_state": state.get("ads_state"),
                    "device_state": state.get("device_state"),
                    "device_name": device_info.get("name"),
                    "device_version": device_info.get("version"),
                    "symbol_count": symbol_count,
                }],
                {
                    "mode": "live",
                    "route": self._route_summary(self.config),
                    "device_info": device_info,
                    "session": self._session_summary(),
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="plc", vendor="beckhoff")
        items: List[Dict[str, Any]] = [
            {
                "type": "notes",
                "source": source,
                "integration": "beckhoff_ads_pyads",
                "relation": [
                    "This connector uses the Beckhoff ADS northbound surface through pyads/adslib.",
                    "Real connectivity depends on ADS routes in both directions plus a reachable TwinCAT runtime.",
                    "Symbol discovery uses get_all_symbols() when the target exposes symbol metadata; otherwise provide known symbol names or an offline catalog.",
                ],
            },
            {
                "type": "configuration",
                "source": source,
                "host": self.config.get("host") if self.config else None,
                "ams_net_id": self.config.get("ams_net_id") if self.config else None,
                "ams_port": self.config.get("ams_port") if self.config else self.DEFAULT_AMS_PORT,
                "route": self._route_summary(self.config) if self.config else {},
            },
            {
                "type": "session_semantics",
                "source": source,
                "transport": "ads",
                "defaults": {"ams_port": 851},
                "read_semantics": [
                    "Symbol reads prefer TwinCAT runtime symbol names and keep requested_symbol for traceability.",
                    "Raw reads require index_group/index_offset plus plc_datatype for deterministic decoding.",
                    "Route helpers are configuration conveniences, not proof that a real bidirectional ADS route is valid in the field.",
                ],
            },
        ]
        if self._catalog:
            items.append({
                "type": "catalog_preview",
                "source": source,
                "count": len(self._catalog),
                "items": self._catalog[: int((self.config or {}).get("catalog_preview_limit", 25))],
            })
        if self._dry_run:
            items.append({
                "type": "dry_run",
                "source": source,
                "items": self._dry_run_symbol_preview(),
            })
            return items
        if not self.connected or not self.client:
            return items
        try:
            state = self._safe_read_state(self.client)
            device_info = self._safe_read_device_info(self.client)
            items.append({
                "type": "runtime",
                "source": source,
                "state": state,
                "device_info": device_info,
            })
            if hasattr(self.client, "get_all_symbols"):
                all_symbols = list(self.client.get_all_symbols() or [])
                query = self._optional_string((self.config or {}).get("discover_query"))
                if query:
                    lowered = query.lower()
                    all_symbols = [item for item in all_symbols if lowered in self._symbol_name(item).lower()]
                limit = int((self.config or {}).get("discover_symbol_limit", self.DEFAULT_DISCOVER_LIMIT))
                preview = [self._serialize_symbol(item) for item in all_symbols[:limit]]
                items.append({
                    "type": "symbols",
                    "source": source,
                    "count": len(all_symbols),
                    "items": preview,
                    "metadata": {
                        "discover_query": query,
                        "preview_limit": limit,
                    },
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["host"] = self._optional_string(normalized.get("host") or normalized.get("ip") or normalized.get("ip_address"))
        normalized["ams_net_id"] = self._optional_string(normalized.get("ams_net_id") or normalized.get("remote_ams_net_id") or normalized.get("target_ams_net_id"))
        normalized["ams_port"] = self._coerce_int(normalized.get("ams_port", self.DEFAULT_AMS_PORT), field="ams_port", minimum=1, maximum=65535)
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 2.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["preflight_on_connect"] = self._coerce_bool(normalized.get("preflight_on_connect", True), field="preflight_on_connect")
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["ensure_local_route"] = self._coerce_bool(normalized.get("ensure_local_route", False), field="ensure_local_route")
        normalized["ensure_remote_route"] = self._coerce_bool(normalized.get("ensure_remote_route", False), field="ensure_remote_route")
        normalized["set_local_ams_net_id"] = self._coerce_bool(normalized.get("set_local_ams_net_id", bool(normalized.get("local_ams_net_id"))), field="set_local_ams_net_id")
        normalized["route_name"] = self._optional_string(normalized.get("route_name"))
        normalized["local_ams_net_id"] = self._optional_string(normalized.get("local_ams_net_id"))
        normalized["local_hostname"] = self._optional_string(normalized.get("local_hostname") or normalized.get("route_host_name") or os.uname().nodename)
        normalized["route_username"] = self._optional_string(normalized.get("route_username") or normalized.get("username"))
        normalized["route_password"] = self._optional_string(normalized.get("route_password") or normalized.get("password"))
        normalized["catalog_format"] = str(normalized.get("catalog_format", "auto")).lower()
        normalized["catalog_case_sensitive"] = self._coerce_bool(normalized.get("catalog_case_sensitive", False), field="catalog_case_sensitive")
        normalized["catalog_delimiter"] = str(normalized.get("catalog_delimiter", ",") or ",")
        normalized["catalog_preview_limit"] = self._coerce_int(normalized.get("catalog_preview_limit", 25), field="catalog_preview_limit", minimum=1, maximum=200)
        normalized["discover_symbol_limit"] = self._coerce_int(normalized.get("discover_symbol_limit", self.DEFAULT_DISCOVER_LIMIT), field="discover_symbol_limit", minimum=1, maximum=1000)
        normalized["symbol_fetch_limit"] = self._coerce_int(normalized.get("symbol_fetch_limit", self.DEFAULT_SYMBOL_FETCH_LIMIT), field="symbol_fetch_limit", minimum=1, maximum=5000)
        normalized["discover_query"] = self._optional_string(normalized.get("discover_query"))
        normalized["symbol_catalog_path"] = self._optional_string(normalized.get("symbol_catalog_path") or normalized.get("dictionary_path"))

        if not normalized["host"]:
            raise ConfigError("host/ip/ip_address is required")
        if not normalized["ams_net_id"]:
            raise ConfigError("ams_net_id is required")
        if normalized["catalog_format"] not in self.CATALOG_FORMATS:
            raise ConfigError("catalog_format must be auto, csv or json")
        if normalized["symbol_catalog_path"] and not Path(normalized["symbol_catalog_path"]).exists():
            raise ConfigError(f"symbol catalog file not found: {normalized['symbol_catalog_path']}")
        if normalized["set_local_ams_net_id"] and not normalized["local_ams_net_id"]:
            raise ConfigError("local_ams_net_id is required when set_local_ams_net_id=true")
        if normalized["ensure_remote_route"]:
            if not normalized["local_ams_net_id"]:
                raise ConfigError("local_ams_net_id is required when ensure_remote_route=true")
            if not normalized["route_username"] or not normalized["route_password"]:
                raise ConfigError("route_username/route_password or username/password are required when ensure_remote_route=true")
        return normalized

    def _normalize_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = self._apply_profile(query)
        effective["operation"] = str(effective.get("operation") or effective.get("mode") or "read").lower()
        if effective["operation"] not in self.VALID_OPERATIONS:
            raise ConfigError(f"operation must be one of {', '.join(sorted(self.VALID_OPERATIONS))}")
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        if effective.get("symbols") is not None and not isinstance(effective.get("symbols"), list):
            raise ConfigError("symbols must be a list")
        if effective.get("raw_items") is not None and not isinstance(effective.get("raw_items"), list):
            raise ConfigError("raw_items must be a list")
        effective["domain"] = self._normalize_domain(effective.get("domain", "raw"))
        return effective

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profiles = self._parse_profiles(self.config.get("profiles"))
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        return merged

    def _parse_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be a mapping or JSON object string") from exc
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {"symbol", "symbols", "raw_items", "domain", "dry_run", "operation"}
        out: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            candidate = dict(profile)
            if "domain" in candidate:
                candidate["domain"] = self._normalize_domain(candidate.get("domain"))
            out[str(name)] = candidate
        return out

    def _create_client(self, pyads: Any, config: Dict[str, Any]):
        factory = self.client_factory or getattr(pyads, "Connection", None)
        if factory is None:
            raise ConfigError("pyads Connection is not available")
        try:
            return factory(config["ams_net_id"], config["ams_port"], config["host"])
        except TypeError:
            return factory(config["ams_net_id"], config["ams_port"])

    def _get_pyads(self):
        if self.pyads_module is not None:
            return self.pyads_module
        try:
            return importlib.import_module("pyads")
        except ImportError as exc:
            raise ConfigError("pyads is required for live Beckhoff ADS connections") from exc

    def _set_local_ams_address(self, pyads: Any, local_ams_net_id: str) -> None:
        if not hasattr(pyads, "open_port") or not hasattr(pyads, "set_local_address") or not hasattr(pyads, "close_port"):
            raise ConfigError("pyads runtime does not expose open_port/set_local_address/close_port for local route setup")
        pyads.open_port()
        try:
            pyads.set_local_address(local_ams_net_id)
        finally:
            pyads.close_port()

    def _ensure_local_route(self, pyads: Any, config: Dict[str, Any]) -> None:
        if not hasattr(pyads, "add_route"):
            raise ConfigError("pyads runtime does not expose add_route for local route setup")
        try:
            pyads.add_route(config["ams_net_id"], config["host"])
        except Exception as exc:
            raise PermanentConnectionError("Failed to add local ADS route", details={"host": config["host"], "ams_net_id": config["ams_net_id"], "error": str(exc)}) from exc

    def _ensure_remote_route(self, pyads: Any, config: Dict[str, Any]) -> None:
        if not hasattr(pyads, "add_route_to_plc") or not hasattr(pyads, "open_port") or not hasattr(pyads, "set_local_address") or not hasattr(pyads, "close_port"):
            raise ConfigError("pyads runtime does not expose route management helpers required for ensure_remote_route")
        pyads.open_port()
        try:
            pyads.set_local_address(config["local_ams_net_id"])
            ok = pyads.add_route_to_plc(
                config["local_ams_net_id"],
                config["local_hostname"],
                config["host"],
                config["route_username"],
                config["route_password"],
                route_name=config.get("route_name"),
            )
            if ok is False:
                raise PermanentConnectionError("Target PLC rejected remote ADS route creation", details={"host": config["host"], "ams_net_id": config["ams_net_id"]})
        finally:
            pyads.close_port()

    def _resolve_requested_items(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        if query["operation"] == "raw":
            raw_items = query.get("raw_items")
            if raw_items is None and query.get("index_group") is not None:
                raw_items = [{
                    "index_group": query.get("index_group"),
                    "index_offset": query.get("index_offset"),
                    "plc_datatype": query.get("plc_datatype"),
                    "target": query.get("target"),
                }]
            for raw in raw_items or []:
                if not isinstance(raw, dict):
                    raise ConfigError("raw_items entries must be objects")
                items.append(self._normalize_raw_item(raw))
            return items

        if query.get("symbol") not in (None, ""):
            items.append(self._normalize_symbol_item(query.get("symbol")))
        for entry in query.get("symbols") or []:
            items.append(self._normalize_symbol_item(entry))
        return self._dedupe_items(items)

    def _normalize_symbol_item(self, value: Any) -> Dict[str, Any]:
        if isinstance(value, dict):
            item = dict(value)
            symbol_name = self._optional_string(item.get("symbol") or item.get("name") or item.get("tag"))
            if not symbol_name:
                raise ConfigError("symbol entry must include symbol/name/tag")
            catalog = self._lookup_catalog(symbol_name)
            normalized = {
                "kind": "symbol",
                "symbol": catalog.get("symbol") if catalog else symbol_name,
                "requested_symbol": symbol_name,
                "plc_datatype": self._optional_string(item.get("plc_datatype") or item.get("datatype") or (catalog or {}).get("plc_datatype")),
                "comment": item.get("comment") or (catalog or {}).get("comment"),
                "group": item.get("group") or (catalog or {}).get("group"),
            }
            return normalized
        symbol_name = self._optional_string(value)
        if not symbol_name:
            raise ConfigError("symbol cannot be empty")
        catalog = self._lookup_catalog(symbol_name)
        return {
            "kind": "symbol",
            "symbol": catalog.get("symbol") if catalog else symbol_name,
            "requested_symbol": symbol_name,
            "plc_datatype": (catalog or {}).get("plc_datatype"),
            "comment": (catalog or {}).get("comment"),
            "group": (catalog or {}).get("group"),
        }

    def _normalize_raw_item(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        if raw.get("index_group") in (None, "") or raw.get("index_offset") in (None, ""):
            raise ConfigError("raw ADS reads require index_group and index_offset")
        return {
            "kind": "raw",
            "index_group": self._coerce_int(raw.get("index_group"), field="index_group", minimum=0),
            "index_offset": self._coerce_int(raw.get("index_offset"), field="index_offset", minimum=0),
            "plc_datatype": self._optional_string(raw.get("plc_datatype") or raw.get("datatype")),
            "target": self._optional_string(raw.get("target")) or f"{raw.get('index_group')}:{raw.get('index_offset')}",
        }

    def _dedupe_items(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        seen = set()
        for item in items:
            key = (
                item.get("kind"),
                item.get("symbol"),
                item.get("index_group"),
                item.get("index_offset"),
            )
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
        return out

    def _read_state_payload(self, source: Dict[str, Any], effective: Dict[str, Any], start: float) -> dict:
        if effective.get("dry_run") or self._dry_run:
            return self.ok(source, str(effective.get("domain", "raw")), [{"ads_state": "RUN", "device_state": 0, "mode": "dry_run"}], {"mode": "dry_run"}, time.time() - start)
        self._ensure_connected()
        state = self._safe_read_state(self.client)
        return self.ok(source, str(effective.get("domain", "raw")), [state], {"mode": "live"}, time.time() - start)

    def _read_device_info_payload(self, source: Dict[str, Any], effective: Dict[str, Any], start: float) -> dict:
        if effective.get("dry_run") or self._dry_run:
            return self.ok(source, str(effective.get("domain", "raw")), [{"name": "TwinCAT Runtime", "version": "unknown", "mode": "dry_run"}], {"mode": "dry_run"}, time.time() - start)
        self._ensure_connected()
        info = self._safe_read_device_info(self.client)
        return self.ok(source, str(effective.get("domain", "raw")), [info], {"mode": "live"}, time.time() - start)

    def _read_symbol_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        symbol_name = item["symbol"]
        plc_type = self._resolve_plc_datatype(item.get("plc_datatype")) if item.get("plc_datatype") else None

        def do_read():
            if plc_type is not None:
                return self.client.read_by_name(symbol_name, plc_type)
            return self.client.read_by_name(symbol_name)

        value, retry_meta = self.with_retry(do_read)
        symbol_meta = self._read_symbol_metadata(symbol_name)
        record = {
            "symbol": symbol_name,
            "requested_symbol": item.get("requested_symbol") or symbol_name,
            "value": self._serialize_value(value),
            "plc_datatype": item.get("plc_datatype") or symbol_meta.get("plc_datatype"),
            "comment": item.get("comment") or symbol_meta.get("comment"),
            "group": item.get("group"),
            "retry": retry_meta,
        }
        if symbol_meta:
            record.update({k: v for k, v in symbol_meta.items() if k not in record or record[k] in (None, "")})
        return record

    def _read_raw_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        plc_type = self._resolve_plc_datatype(item.get("plc_datatype")) if item.get("plc_datatype") else None
        if plc_type is None:
            raise ConfigError("raw ADS reads require plc_datatype so pyads can decode the value")

        def do_read():
            return self.client.read(item["index_group"], item["index_offset"], plc_type)

        value, retry_meta = self.with_retry(do_read)
        return {
            "target": item["target"],
            "index_group": item["index_group"],
            "index_offset": item["index_offset"],
            "plc_datatype": item.get("plc_datatype"),
            "value": self._serialize_value(value),
            "retry": retry_meta,
        }

    def _safe_read_state(self, client: Any) -> Dict[str, Any]:
        if not hasattr(client, "read_state"):
            return {"ads_state": None, "device_state": None}

        def do_read():
            return client.read_state()

        state, retry_meta = self.with_retry(do_read)
        ads_state = None
        device_state = None
        if isinstance(state, tuple) and len(state) >= 2:
            ads_state, device_state = state[0], state[1]
        else:
            ads_state = getattr(state, "ads_state", None) or getattr(state, "AdsState", None)
            device_state = getattr(state, "device_state", None) or getattr(state, "DeviceState", None)
        return {
            "ads_state": self._serialize_scalar(ads_state),
            "device_state": self._serialize_scalar(device_state),
            "retry": retry_meta,
        }

    def _safe_read_device_info(self, client: Any) -> Dict[str, Any]:
        if not hasattr(client, "read_device_info"):
            return {"name": None, "version": None}

        def do_read():
            return client.read_device_info()

        info, retry_meta = self.with_retry(do_read)
        name = None
        version = None
        if isinstance(info, tuple) and len(info) >= 2:
            name, version = info[0], info[1]
        else:
            name = getattr(info, "name", None) or getattr(info, "Name", None)
            version = getattr(info, "version", None) or getattr(info, "Version", None)
        return {
            "name": self._serialize_scalar(name),
            "version": self._serialize_scalar(version),
            "retry": retry_meta,
        }

    def _read_symbol_metadata(self, symbol_name: str) -> Dict[str, Any]:
        if not hasattr(self.client, "get_symbol"):
            catalog = self._lookup_catalog(symbol_name)
            return dict(catalog or {})
        try:
            symbol = self.client.get_symbol(symbol_name)
        except Exception:
            catalog = self._lookup_catalog(symbol_name)
            return dict(catalog or {})
        data = self._serialize_symbol(symbol)
        if not data:
            catalog = self._lookup_catalog(symbol_name)
            return dict(catalog or {})
        return data

    def _resolve_plc_datatype(self, datatype: Optional[str]):
        if not datatype:
            return None
        pyads = self._get_pyads()
        text = str(datatype).strip().upper()
        array_length = None
        if text.endswith("]") and "[" in text:
            base, length = text[:-1].split("[", 1)
            text = base.strip()
            try:
                array_length = int(length)
            except ValueError as exc:
                raise ConfigError(f"Invalid PLC datatype array syntax: {datatype}") from exc
        attr_name = self.DATATYPE_ALIASES.get(text) or self.DATATYPE_ALIASES.get(text.replace(" ", ""))
        if not attr_name:
            raise ConfigError(f"Unsupported PLC datatype: {datatype}")
        if array_length is None:
            plc_type = getattr(pyads, attr_name, None)
            if plc_type is None:
                raise ConfigError(f"pyads is missing datatype constant {attr_name}")
            return plc_type
        arr_attr = f"PLCTYPE_ARR_{text}"
        factory = getattr(pyads, arr_attr, None)
        if factory is None:
            raise ConfigError(f"pyads is missing array datatype factory {arr_attr}")
        return factory(array_length)

    def _load_symbol_catalog(self, config: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        path_value = config.get("symbol_catalog_path")
        if not path_value:
            return [], {}
        path = Path(str(path_value))
        fmt = str(config.get("catalog_format", "auto")).lower()
        if fmt == "auto":
            fmt = "json" if path.suffix.lower() == ".json" else "csv"
        rows: List[Dict[str, Any]]
        if fmt == "json":
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw = raw.get("records") or raw.get("items") or raw.get("symbols") or []
            if not isinstance(raw, list):
                raise ConfigError("JSON symbol catalog must be a list or object with records/items/symbols")
            rows = [self._normalize_catalog_record(item) for item in raw if isinstance(item, dict)]
        else:
            with path.open("r", newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle, delimiter=str(config.get("catalog_delimiter", ",") or ","))
                rows = [self._normalize_catalog_record(dict(row)) for row in reader]
        rows = [row for row in rows if row.get("symbol")]
        case_sensitive = bool(config.get("catalog_case_sensitive", False))
        index: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            for key in [row.get("symbol"), row.get("alias"), row.get("name")]:
                if not key:
                    continue
                normalized_key = key if case_sensitive else key.lower()
                index.setdefault(normalized_key, row)
        return rows, index

    def _normalize_catalog_record(self, row: Dict[str, Any]) -> Dict[str, Any]:
        normalized = {str(k).strip(): self._stringify(v) for k, v in row.items()}
        return {
            "symbol": normalized.get("symbol") or normalized.get("name") or normalized.get("tag"),
            "alias": normalized.get("alias") or normalized.get("short_name"),
            "name": normalized.get("name") or normalized.get("symbol") or normalized.get("tag"),
            "plc_datatype": normalized.get("plc_datatype") or normalized.get("datatype") or normalized.get("type") or normalized.get("symtype"),
            "comment": normalized.get("comment") or normalized.get("description"),
            "group": normalized.get("group") or normalized.get("area") or normalized.get("namespace"),
            "index_group": normalized.get("index_group"),
            "index_offset": normalized.get("index_offset"),
            "raw": normalized,
        }

    def _lookup_catalog(self, key: str) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        normalized = key if self.config.get("catalog_case_sensitive", False) else key.lower()
        return self._catalog_index.get(normalized)

    def _serialize_symbol(self, symbol: Any) -> Dict[str, Any]:
        if symbol is None:
            return {}
        data = {
            "symbol": self._serialize_scalar(getattr(symbol, "name", None) or getattr(symbol, "symbol", None)),
            "plc_datatype": self._serialize_scalar(getattr(symbol, "symbol_type", None) or getattr(symbol, "symtype", None)),
            "comment": self._serialize_scalar(getattr(symbol, "comment", None)),
            "index_group": self._serialize_scalar(getattr(symbol, "index_group", None)),
            "index_offset": self._serialize_scalar(getattr(symbol, "index_offset", None)),
        }
        return {k: v for k, v in data.items() if v is not None}

    def _symbol_name(self, symbol: Any) -> str:
        return str(getattr(symbol, "name", None) or getattr(symbol, "symbol", None) or "")

    def _dry_run_symbol_preview(self) -> List[Dict[str, Any]]:
        if self._catalog:
            return self._catalog[: min(len(self._catalog), 5)]
        return [
            {"symbol": "MAIN.bPumpRun", "plc_datatype": "BOOL", "comment": "Example BOOL output"},
            {"symbol": "MAIN.rTankLevel", "plc_datatype": "REAL", "comment": "Example REAL value"},
            {"symbol": "GVL.iBatchCount", "plc_datatype": "DINT", "comment": "Example counter"},
        ]

    def _dry_run_record(self, item: Dict[str, Any], *, position: int) -> Dict[str, Any]:
        if item.get("kind") == "raw":
            return {
                "target": item.get("target"),
                "index_group": item.get("index_group"),
                "index_offset": item.get("index_offset"),
                "plc_datatype": item.get("plc_datatype"),
                "value": position,
                "mode": "dry_run",
            }
        return {
            "symbol": item.get("symbol"),
            "requested_symbol": item.get("requested_symbol") or item.get("symbol"),
            "plc_datatype": item.get("plc_datatype") or "UNKNOWN",
            "comment": item.get("comment"),
            "group": item.get("group"),
            "value": position,
            "mode": "dry_run",
        }

    def _route_summary(self, config: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "ensure_local_route": bool(config.get("ensure_local_route")),
            "ensure_remote_route": bool(config.get("ensure_remote_route")),
            "local_ams_net_id": config.get("local_ams_net_id"),
            "local_hostname": config.get("local_hostname"),
            "route_name": config.get("route_name"),
        }


    def _session_summary(self) -> Dict[str, Any]:
        if not self.config:
            return {}
        return {
            "transport": "ads",
            "host": self.config.get("host"),
            "ams_net_id": self.config.get("ams_net_id"),
            "ams_port": self.config.get("ams_port"),
            "connected": bool(self.connected),
            "dry_run": bool(self._dry_run),
            "route": self._route_summary(self.config),
        }

    def _query_trace(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "symbols": [
                {
                    "symbol": item.get("symbol"),
                    "requested_symbol": item.get("requested_symbol"),
                    "plc_datatype": item.get("plc_datatype"),
                }
                for item in items if item.get("kind") == "symbol"
            ],
            "raw_items": [
                {
                    "target": item.get("target"),
                    "index_group": item.get("index_group"),
                    "index_offset": item.get("index_offset"),
                    "plc_datatype": item.get("plc_datatype"),
                }
                for item in items if item.get("kind") == "raw"
            ],
        }

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, AuthError):
            return {"code": "auth_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ConfigError):
            code = "not_connected" if str(exc) == "Connector is not connected" else "config_error"
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, DiscoverError):
            return {"code": "discover_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ReadError):
            return {"code": "read_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, PermanentConnectionError):
            return {"code": "permanent_connection_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, TransientConnectionError):
            return {"code": "transient_connection_error", "message": str(exc), "details": getattr(exc, "details", {})}
        name = exc.__class__.__name__.lower()
        message = str(exc)
        if "auth" in name or "login" in message.lower() or "password" in message.lower():
            return {"code": "auth_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}
        if "timeout" in name or "timed out" in message.lower() or "router" in message.lower() or "target machine not found" in message.lower():
            return {"code": "transient_connection_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}
        return {"code": "connector_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}

    def _sanitize_for_log(self, value: Any) -> Any:
        sensitive = {
            "password",
            "route_password",
            "username",
            "route_username",
        }
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                out[key] = "***" if str(key).lower() in sensitive and item else self._sanitize_for_log(item)
            return out
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        if isinstance(value, tuple):
            return [self._sanitize_for_log(item) for item in value]
        return value

    def _normalize_domain(self, value: Any) -> str:
        domain = str(value or "raw").strip().lower()
        if domain not in DOMAIN_VALUES:
            raise ConfigError("domain must be one of: raw, production, maintenance, energy, quality")
        return domain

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

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

    def _stringify(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _serialize_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {str(k): self._serialize_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self._serialize_value(v) for v in value]
        return self._serialize_scalar(value)

    def _serialize_scalar(self, value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

from __future__ import annotations

import csv
import json
import os
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, ConnectorError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception


class IEC61850Connector(BaseConnector):
    """IEC 61850 client connector over MMS using pyiec61850/libiec61850.

    Scope intentionally covered locally:
    - northbound MMS client connectivity to IEC 61850 IEDs/servers
    - reads of explicit object references with Functional Constraint (FC)
    - offline model ingestion from SCL/ICD/CID/SCD files for discovery and alias resolution
    - optional CSV/JSON object catalog for aliases / tags / descriptions
    - bounded discovery previews and dry-run mode for local validation

    Explicitly not covered here:
    - GOOSE subscriber/publisher workflows
    - Sampled Values capture/subscription
    - report control block subscriptions / buffered report streams
    - write / control operations
    - end-to-end validation against a real IED from this local environment
    """

    connector_id = "iec61850"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 12
    max_retries = 2

    DEFAULT_PORT = 102
    VALID_FC = {"ST", "MX", "SP", "SV", "CF", "DC", "SG", "SE", "SR", "OR", "BL", "EX", "CO", "US", "MS", "RP", "BR", "LG", "GO", "GS", "ALL"}
    CATALOG_FORMATS = {"auto", "csv", "json"}
    PROFILE_FIELDS = {"object_reference", "object_references", "tag", "tags", "dataset", "datasets", "fc", "domain", "dry_run", "expected_type"}

    bridge_factory = None

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._dry_run = False
        self._bridge_meta: Dict[str, Any] = {}
        self._model_summary: Dict[str, Any] = {}
        self._object_catalog: List[Dict[str, Any]] = []
        self._object_index: Dict[str, Dict[str, Any]] = {}
        self._dataset_index: Dict[str, Dict[str, Any]] = {}

    def connect(self, config: dict) -> bool:
        start = time.time()
        self.disconnect()
        try:
            normalized = self._normalize_config(config or {})
            self.config = normalized
            self._dry_run = bool(normalized.get("dry_run", False))
            self.timeout_seconds = int(float(normalized["timeout_seconds"]))
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            self._object_catalog, self._object_index, self._dataset_index, self._model_summary = self._load_models(normalized)
            self.source(
                host=normalized["host"],
                source_type="ot",
                vendor="iec61850",
                extra={
                    "protocol": "mms",
                    "port": normalized["port"],
                    "transport_security": normalized["transport_security"],
                    "ied_name": normalized.get("ied_name"),
                },
            )

            log_event(
                "info",
                "iec61850.connect.configured",
                connector=self.connector_id,
                source=self._last_source,
                config=self._sanitize_for_log(normalized),
            )

            if self._dry_run:
                self.client = None
                self.connected = True
                self._bridge_meta = {
                    "mode": "dry_run",
                    "catalog_records": len(self._object_catalog),
                    "datasets": len(self._dataset_index),
                    "elapsed_seconds": round(time.time() - start, 3),
                }
                return True

            bridge = self._build_bridge(normalized)

            def _do_connect():
                return bridge.connect()

            (_result, retry_meta) = self.with_retry(_do_connect)
            self.client = bridge
            self.connected = True
            self._bridge_meta = {
                "mode": "live",
                "bridge": bridge.describe(),
                "catalog_records": len(self._object_catalog),
                "datasets": len(self._dataset_index),
                "retry": retry_meta,
                "elapsed_seconds": round(time.time() - start, 3),
            }
            log_event("info", "iec61850.connect.success", connector=self.connector_id, bridge=self._bridge_meta)
            return True
        except Exception as exc:
            log_event(
                "error",
                "iec61850.connect.failed",
                connector=self.connector_id,
                error=self._error_payload(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self._object_catalog = []
            self._object_index = {}
            self._dataset_index = {}
            self._model_summary = {}
            self._bridge_meta = {
                "mode": "failed",
                "elapsed_seconds": round(time.time() - start, 3),
                "last_error": str(exc),
            }
            return False

    def disconnect(self) -> None:
        client = self.client
        if client and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass
        self.config = {}
        self._dry_run = False
        self._bridge_meta = {}
        self._model_summary = {}
        self._object_catalog = []
        self._object_index = {}
        self._dataset_index = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="ot", vendor="iec61850", extra={"protocol": "mms"})
        try:
            effective = self._normalize_query(query or {})
            requested = self._resolve_requested_items(effective)
            if not requested:
                raise ReadError("At least one object_reference/tag/dataset is required")

            if effective.get("dry_run") or self._dry_run:
                records = [self._dry_run_record(item, index=i + 1) for i, item in enumerate(requested)]
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    {
                        "mode": "dry_run",
                        "requested": len(records),
                        "record_count": len(records),
                        "catalog_records": len(self._object_catalog),
                        "datasets": len(self._dataset_index),
                        "transport": "mms",
                        "session": self._session_summary(),
                        "addressing": self._query_trace(requested),
                        "preflight_summary": self._preflight_summary(),
                        **({"profile": effective["profile"]} if effective.get("profile") else {}),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            max_items = int(self.config.get("read_max_items", 50))
            if len(requested) > max_items:
                raise ReadError(f"Requested {len(requested)} items, above configured max of {max_items}")

            records: List[Dict[str, Any]] = []
            errors: List[Dict[str, Any]] = []
            for item in requested:
                try:
                    records.append(self._read_single_item(item))
                except Exception as exc:
                    errors.append({
                        "object_reference": item.get("object_reference"),
                        "fc": item.get("fc"),
                        "code": self._error_payload(exc)["code"],
                        "message": str(exc),
                        "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {},
                    })

            metadata = {
                "mode": "live",
                "transport": "mms",
                "requested": len(requested),
                "record_count": len(records),
                "succeeded": len(records),
                "failed": len(errors),
                "catalog_records": len(self._object_catalog),
                "datasets": len(self._dataset_index),
                "bridge": self._bridge_meta.get("bridge"),
                "session": self._session_summary(),
                "addressing": self._query_trace(requested),
                "preflight_summary": self._preflight_summary(),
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
                    error={"code": "partial_read", "message": "Some IEC 61850 objects could not be read", "details": {"errors": errors}},
                )
            if errors:
                first = errors[0]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"errors": errors})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            payload = self._error_payload(exc)
            log_event("error", "iec61850.read.failed", connector=self.connector_id, error=payload, query=self._sanitize_for_log(dict(query or {})))
            return self.fail(source, payload["message"], time.time() - start, code=payload["code"], details=payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="ot", vendor="iec61850", extra={"protocol": "mms"})
        try:
            if self._dry_run:
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "host": self.config.get("host"),
                        "port": self.config.get("port"),
                        "transport": "mms",
                        "transport_security": self.config.get("transport_security"),
                        "ied_name": self.config.get("ied_name"),
                        "catalog_records": len(self._object_catalog),
                        "datasets": len(self._dataset_index),
                    }],
                    {"mode": "dry_run", "model_summary": self._model_summary, "session": self._session_summary(), "preflight_summary": self._preflight_summary()},
                    time.time() - start,
                )

            self._ensure_connected()
            device_list = self.client.list_logical_devices(limit=int(self.config.get("discover_max_items", 100)))
            server_files = self.client.list_server_files(limit=20)
            state = self.client.get_state()
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "host": self.config.get("host"),
                    "port": self.config.get("port"),
                    "transport": "mms",
                    "ied_name": self.config.get("ied_name"),
                    "logical_device_count": len(device_list),
                    "server_file_count": len(server_files),
                    "state": state,
                }],
                {
                    "mode": "live",
                    "logical_devices_preview": device_list[:10],
                    "server_files_preview": server_files[:10],
                    "bridge": self._bridge_meta,
                    "model_summary": self._model_summary,
                    "session": self._session_summary(),
                    "preflight_summary": self._preflight_summary(),
                },
                time.time() - start,
            )
        except Exception as exc:
            payload = self._error_payload(exc)
            return self.fail(source, payload["message"], time.time() - start, code=payload["code"], details=payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="ot", vendor="iec61850", extra={"protocol": "mms"})
        items: List[Dict[str, Any]] = [{
            "type": "notes",
            "source": source,
            "transport": "MMS",
            "relation": [
                "This connector targets IEC 61850 northbound MMS client access to IEDs/servers.",
                "It supports live MMS object reads plus offline SCL/ICD/CID/SCD parsing for local discovery and alias resolution.",
                "GOOSE, Sampled Values, report subscriptions and control/write workflows are explicitly out of scope in this connector.",
            ],
        }]

        if self._model_summary:
            items.append({
                "type": "model_summary",
                "source": source,
                **self._model_summary,
            })
        if self._object_catalog:
            items.append({
                "type": "catalog_preview",
                "source": source,
                "count": len(self._object_catalog),
                "items": self._object_catalog[: int(self.config.get("catalog_preview_limit", 25) or 25)],
            })
        if self._dataset_index:
            dataset_items = list(self._dataset_index.values())[: int(self.config.get("discover_dataset_limit", 25) or 25)]
            items.append({
                "type": "datasets",
                "source": source,
                "count": len(self._dataset_index),
                "items": dataset_items,
            })

        items.append({
            "type": "session_semantics",
            "source": source,
            "transport": "mms",
            "addressing": {
                "ied_name": self.config.get("ied_name") if self.config else None,
                "point_identity": ["object_reference", "functional_constraint"],
                "dataset_identity": ["dataset name from SCL/model", "member object_reference + fc"],
            },
            "read_semantics": [
                "Reads are explicit MMS object reads by object_reference plus FC, optionally resolved from offline model/catalog metadata.",
                "Offline SCL/catalog resolution improves traceability but does not prove a live IED exposes every object the same way.",
                "Transport security here only models config intent; real TLS/libiec61850 deployment and interoperability remain field validation work.",
            ],
        })
        items.append({
            "type": "preflight_summary",
            "source": source,
            **self._preflight_summary(),
        })

        if self._dry_run:
            if not self._object_catalog:
                items.append({
                    "type": "browse_preview",
                    "source": source,
                    "items": [
                        {"logical_device": "IED1LD0", "logical_node": "LLN0", "object_reference": "IED1LD0/LLN0.Mod.stVal", "fc": "ST", "mode": "dry_run"},
                        {"logical_device": "IED1LD0", "logical_node": "MMXU1", "object_reference": "IED1LD0/MMXU1.TotW.mag.f", "fc": "MX", "mode": "dry_run"},
                    ],
                })
            return items

        if not self.connected or not self.client:
            return items

        try:
            limit = int(self.config.get("discover_max_items", 100))
            device_limit = int(self.config.get("discover_device_limit", 20))
            logical_node_limit = int(self.config.get("discover_logical_node_limit", 20))
            data_object_limit = int(self.config.get("discover_data_object_limit", 50))
            preview: List[Dict[str, Any]] = []
            for ld in self.client.list_logical_devices(limit=device_limit):
                ln_refs = self.client.list_logical_nodes(ld, limit=logical_node_limit)
                for ln_ref in ln_refs:
                    preview.append({
                        "type": "logical_node",
                        "logical_device": ld,
                        "logical_node": ln_ref,
                    })
                    if len(preview) >= limit:
                        break
                    for data_object in self.client.list_data_objects(ln_ref, limit=data_object_limit):
                        preview.append({
                            "type": "data_object",
                            "logical_device": ld,
                            "logical_node": ln_ref,
                            "object_reference": f"{ln_ref}.{data_object}",
                        })
                        if len(preview) >= limit:
                            break
                    if len(preview) >= limit:
                        break
                if len(preview) >= limit:
                    break
            items.append({
                "type": "browse_preview",
                "source": source,
                "items": preview,
                "metadata": {
                    "count": len(preview),
                    "discover_max_items": limit,
                    "discover_device_limit": device_limit,
                    "discover_logical_node_limit": logical_node_limit,
                    "discover_data_object_limit": data_object_limit,
                },
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))


    def _session_summary(self) -> Dict[str, Any]:
        return {
            "target": self.config.get("host"),
            "port": self.config.get("port"),
            "transport_security": self.config.get("transport_security"),
            "ied_name": self.config.get("ied_name"),
            "connected": bool(self.connected),
            "dry_run": bool(self._dry_run),
            "catalog_records": len(self._object_catalog),
            "datasets": len(self._dataset_index),
        }

    def _preflight_summary(self) -> Dict[str, Any]:
        return {
            "mode": "config_only" if not self.connected or self._dry_run else "runtime_open",
            "dependency_runtime": "pyiec61850/libiec61850 required for live MMS sessions",
            "dependency_available": hasattr(self.client, "read_object") if self.client else bool(self._dry_run),
            "offline_model_loaded": bool(self._model_summary),
            "catalog_loaded": bool(self._object_catalog),
            "known_profiles": sorted(self.config.get("profiles", {}).keys()) if self.config else [],
        }

    def _query_trace(self, requested: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "request_count": len(requested),
            "object_references": [str(item.get("object_reference")) for item in requested],
            "functional_constraints": sorted({str(item.get("fc")) for item in requested if item.get("fc")}),
            "logical_devices": sorted({str(item.get("logical_device")) for item in requested if item.get("logical_device")}),
            "logical_nodes": sorted({str(item.get("logical_node")) for item in requested if item.get("logical_node")}),
            "resolution_sources": sorted({str(item.get("resolution_source")) for item in requested if item.get("resolution_source")}),
        }

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)
        normalized["host"] = self._optional_string(normalized.get("host") or normalized.get("ip") or normalized.get("hostname"))
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_PORT), field="port", minimum=1, maximum=65535)
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.1)
        normalized["request_timeout_seconds"] = self._coerce_float(normalized.get("request_timeout_seconds", normalized["timeout_seconds"]), field="request_timeout_seconds", minimum=0.1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 2.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["transport_security"] = str(normalized.get("transport_security", "none") or "none").lower()
        normalized["local_ip_address"] = self._optional_string(normalized.get("local_ip_address"))
        normalized["local_port"] = self._coerce_optional_int(normalized.get("local_port"), field="local_port", minimum=0, maximum=65535)
        normalized["ied_name"] = self._optional_string(normalized.get("ied_name"))
        normalized["expected_type"] = self._optional_string(normalized.get("expected_type"))
        normalized["read_max_items"] = self._coerce_int(normalized.get("read_max_items", 50), field="read_max_items", minimum=1, maximum=1000)
        normalized["discover_max_items"] = self._coerce_int(normalized.get("discover_max_items", 100), field="discover_max_items", minimum=1, maximum=2000)
        normalized["discover_device_limit"] = self._coerce_int(normalized.get("discover_device_limit", 20), field="discover_device_limit", minimum=1, maximum=200)
        normalized["discover_logical_node_limit"] = self._coerce_int(normalized.get("discover_logical_node_limit", 20), field="discover_logical_node_limit", minimum=1, maximum=500)
        normalized["discover_data_object_limit"] = self._coerce_int(normalized.get("discover_data_object_limit", 50), field="discover_data_object_limit", minimum=1, maximum=500)
        normalized["discover_dataset_limit"] = self._coerce_int(normalized.get("discover_dataset_limit", 25), field="discover_dataset_limit", minimum=1, maximum=500)
        normalized["catalog_preview_limit"] = self._coerce_int(normalized.get("catalog_preview_limit", 25), field="catalog_preview_limit", minimum=1, maximum=200)
        normalized["catalog_case_sensitive"] = self._coerce_bool(normalized.get("catalog_case_sensitive", False), field="catalog_case_sensitive")
        normalized["catalog_format"] = str(normalized.get("catalog_format", "auto") or "auto").lower()
        normalized["catalog_delimiter"] = str(normalized.get("catalog_delimiter", ",") or ",")
        normalized["object_catalog_path"] = self._optional_string(normalized.get("object_catalog_path") or normalized.get("dictionary_path"))
        normalized["model_path"] = self._optional_string(normalized.get("model_path") or normalized.get("scl_path") or normalized.get("icd_path") or normalized.get("cid_path") or normalized.get("scd_path"))
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))

        if normalized["transport_security"] not in {"none", "tls"}:
            raise ConfigError("transport_security must be none or tls")
        if normalized["catalog_format"] not in self.CATALOG_FORMATS:
            raise ConfigError("catalog_format must be auto, csv or json")
        if not normalized["dry_run"] and not normalized["host"]:
            raise ConfigError("host is required unless dry_run=true")
        if normalized["object_catalog_path"] and not Path(normalized["object_catalog_path"]).exists():
            raise ConfigError(f"object_catalog_path not found: {normalized['object_catalog_path']}")
        if normalized["model_path"] and not Path(normalized["model_path"]).exists():
            raise ConfigError(f"model_path not found: {normalized['model_path']}")
        return normalized

    def _normalize_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = self._apply_profile(query)
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        if effective.get("fc") not in (None, ""):
            effective["fc"] = self._normalize_fc(effective.get("fc"))
        if effective.get("expected_type") not in (None, ""):
            effective["expected_type"] = str(effective["expected_type"]).strip().lower()
        return effective

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profile = self.config.get("profiles", {}).get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        return merged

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
        out: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - self.PROFILE_FIELDS)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            normalized = dict(profile)
            if normalized.get("fc") not in (None, ""):
                normalized["fc"] = self._normalize_fc(normalized.get("fc"))
            out[str(name)] = normalized
        return out

    def _resolve_requested_items(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        default_fc = query.get("fc")
        expected_type = query.get("expected_type")

        if query.get("object_reference") not in (None, ""):
            items.append(self._resolve_item(query.get("object_reference"), fc=default_fc, expected_type=expected_type, resolution_source="query.object_reference"))
        for entry in self._coerce_request_list(query.get("object_references")):
            items.append(self._resolve_item(entry, fc=default_fc, expected_type=expected_type, resolution_source="query.object_references"))
        if query.get("tag") not in (None, ""):
            items.append(self._resolve_item(query.get("tag"), fc=default_fc, expected_type=expected_type, resolution_source="query.tag"))
        for entry in self._coerce_request_list(query.get("tags")):
            items.append(self._resolve_item(entry, fc=default_fc, expected_type=expected_type, resolution_source="query.tags"))

        dataset_names = []
        if query.get("dataset") not in (None, ""):
            dataset_names.append(str(query.get("dataset")))
        dataset_names.extend(self._coerce_request_list(query.get("datasets")))
        for name in dataset_names:
            dataset = self._dataset_index.get(self._catalog_key(name))
            if not dataset:
                raise ReadError(f"Unknown dataset: {name}")
            for member in dataset.get("members", []):
                items.append(self._resolve_item(member.get("object_reference"), fc=member.get("fc") or default_fc, expected_type=expected_type, resolution_source=f"dataset:{dataset.get('name') or name}"))

        deduped: List[Dict[str, Any]] = []
        seen = set()
        for item in items:
            key = (item.get("object_reference"), item.get("fc"))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped

    def _resolve_item(self, value: Any, *, fc: Optional[str], expected_type: Optional[str], resolution_source: str) -> Dict[str, Any]:
        if isinstance(value, dict):
            value_fc = value.get("fc") or fc
            return self._resolve_item(value.get("object_reference") or value.get("tag") or value.get("alias"), fc=value_fc, expected_type=value.get("expected_type") or expected_type, resolution_source=resolution_source)
        ref = self._optional_string(value)
        if not ref:
            raise ConfigError("Requested object reference/tag cannot be empty")
        catalog = self._object_index.get(self._catalog_key(ref))
        if catalog:
            return {
                "object_reference": catalog.get("object_reference") or ref,
                "fc": self._normalize_fc(catalog.get("fc") or fc or "ST"),
                "tag": catalog.get("tag") or catalog.get("alias") or catalog.get("leaf") or ref,
                "logical_device": catalog.get("logical_device"),
                "logical_node": catalog.get("logical_node"),
                "description": catalog.get("description"),
                "expected_type": (catalog.get("expected_type") or expected_type or "").lower() or None,
                "resolution_source": f"catalog:{resolution_source}",
            }
        return {
            "object_reference": ref,
            "fc": self._normalize_fc(fc or self._infer_fc_from_reference(ref) or "ST"),
            "tag": ref.split(".")[-1],
            "logical_device": self._extract_logical_device(ref),
            "logical_node": self._extract_logical_node(ref),
            "description": None,
            "expected_type": (expected_type or "").lower() or None,
            "resolution_source": resolution_source,
        }

    def _read_single_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        object_reference = item["object_reference"]
        fc = self._normalize_fc(item.get("fc") or "ST")

        def _do_read():
            return self.client.read_object(object_reference, fc)

        try:
            payload, retry_meta = self.with_retry(_do_read)
        except Exception as exc:
            if is_transient_exception(exc):
                self._reconnect()
                payload, retry_meta = self.with_retry(_do_read)
            else:
                raise

        value = payload.get("value") if isinstance(payload, dict) else payload
        record = {
            "object_reference": object_reference,
            "fc": fc,
            "tag": item.get("tag") or object_reference.split(".")[-1],
            "logical_device": item.get("logical_device") or self._extract_logical_device(object_reference),
            "logical_node": item.get("logical_node") or self._extract_logical_node(object_reference),
            "description": item.get("description"),
            "value": self._serialize_value(value),
            "value_type": payload.get("value_type") if isinstance(payload, dict) else None,
            "mms_type": payload.get("mms_type") if isinstance(payload, dict) else None,
            "quality": payload.get("quality") if isinstance(payload, dict) else None,
            "timestamp": payload.get("timestamp") if isinstance(payload, dict) else None,
            "retry": retry_meta,
            "resolution_source": item.get("resolution_source"),
        }
        expected_type = item.get("expected_type")
        if expected_type and not self._value_matches_expected_type(value, expected_type):
            raise ReadError(
                f"Value type mismatch for {object_reference}: expected {expected_type}",
                details={"object_reference": object_reference, "expected_type": expected_type, "actual_type": type(value).__name__},
            )
        return record

    def _build_bridge(self, config: Dict[str, Any]):
        factory = self.bridge_factory or PyIEC61850Bridge
        return factory(config)

    def _reconnect(self) -> None:
        if not self.config:
            raise ConfigError("No saved configuration to reconnect")
        reconnect_config = dict(self.config)
        reconnect_config["dry_run"] = False
        log_event("warning", "iec61850.reconnect.attempt", connector=self.connector_id, host=reconnect_config.get("host"), port=reconnect_config.get("port"))
        self.disconnect()
        if not self.connect(reconnect_config):
            raise TransientConnectionError("Reconnection to IEC 61850 server failed", details={"host": reconnect_config.get("host"), "port": reconnect_config.get("port")})

    def _load_models(self, config: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        datasets: List[Dict[str, Any]] = []
        summary: Dict[str, Any] = {}

        model_path = config.get("model_path")
        if model_path:
            scl_rows, scl_datasets, scl_summary = self._parse_scl_model(Path(model_path), ied_name=config.get("ied_name"))
            rows.extend(scl_rows)
            datasets.extend(scl_datasets)
            summary = scl_summary
            if not config.get("ied_name") and scl_summary.get("ied_name"):
                self.config["ied_name"] = scl_summary.get("ied_name")

        catalog_path = config.get("object_catalog_path")
        if catalog_path:
            rows.extend(self._load_object_catalog(Path(catalog_path), config))

        deduped_rows: List[Dict[str, Any]] = []
        index: Dict[str, Dict[str, Any]] = {}
        dataset_index: Dict[str, Dict[str, Any]] = {}
        case_sensitive = bool(config.get("catalog_case_sensitive", False))
        seen_refs = set()
        for row in rows:
            ref = row.get("object_reference")
            fc = row.get("fc")
            if not ref:
                continue
            row["fc"] = self._normalize_fc(fc or self._infer_fc_from_reference(ref) or "ST")
            key = (ref if case_sensitive else ref.lower(), row["fc"])
            if key in seen_refs:
                continue
            seen_refs.add(key)
            deduped_rows.append(row)
            for alias in self._catalog_aliases(row):
                index.setdefault(alias if case_sensitive else alias.lower(), row)
        for dataset in datasets:
            name = dataset.get("name")
            if not name:
                continue
            dataset_index[self._catalog_key(name, case_sensitive=case_sensitive)] = dataset
            if dataset.get("reference"):
                dataset_index.setdefault(self._catalog_key(dataset["reference"], case_sensitive=case_sensitive), dataset)
        if summary and not summary.get("object_count"):
            summary["object_count"] = len(deduped_rows)
        if summary and not summary.get("dataset_count"):
            summary["dataset_count"] = len(dataset_index)
        return deduped_rows, index, dataset_index, summary

    def _load_object_catalog(self, path: Path, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        fmt = str(config.get("catalog_format", "auto") or "auto").lower()
        if fmt == "auto":
            fmt = "json" if path.suffix.lower() == ".json" else "csv"
        rows: List[Dict[str, Any]] = []
        if fmt == "json":
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw = raw.get("records") or raw.get("items") or raw.get("objects") or []
            if not isinstance(raw, list):
                raise ConfigError("JSON object catalog must be a list or object with records/items/objects")
            iterable = [item for item in raw if isinstance(item, dict)]
        else:
            with path.open("r", newline="", encoding="utf-8-sig") as handle:
                iterable = list(csv.DictReader(handle, delimiter=str(config.get("catalog_delimiter", ",") or ",")))
        for row in iterable:
            normalized = {str(k).strip(): self._stringify(v) for k, v in dict(row).items()}
            object_reference = normalized.get("object_reference") or normalized.get("reference") or normalized.get("path") or normalized.get("address")
            if not object_reference:
                continue
            rows.append({
                "object_reference": object_reference,
                "fc": normalized.get("fc"),
                "tag": normalized.get("tag") or normalized.get("alias") or normalized.get("name"),
                "alias": normalized.get("alias") or normalized.get("tag"),
                "leaf": normalized.get("leaf") or object_reference.split(".")[-1],
                "logical_device": normalized.get("logical_device") or self._extract_logical_device(object_reference),
                "logical_node": normalized.get("logical_node") or self._extract_logical_node(object_reference),
                "description": normalized.get("description") or normalized.get("comment"),
                "expected_type": normalized.get("expected_type") or normalized.get("type"),
                "source": "catalog",
                "raw": normalized,
            })
        return rows

    def _parse_scl_model(self, path: Path, *, ied_name: Optional[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        tree = ET.parse(path)
        root = tree.getroot()
        ns_uri = root.tag.split("}", 1)[0][1:] if root.tag.startswith("{") else ""
        ns = {"scl": ns_uri} if ns_uri else {}
        def q(name: str) -> str:
            return f"scl:{name}" if ns else name

        ieds = root.findall(f".//{q('IED')}", ns)
        chosen = None
        if ied_name:
            for item in ieds:
                if item.get("name") == ied_name:
                    chosen = item
                    break
        if chosen is None and ieds:
            chosen = ieds[0]
        if chosen is None:
            raise ConfigError(f"No IED element found in model file: {path}")

        actual_ied_name = chosen.get("name")
        access_point = chosen.find(q("AccessPoint"), ns)
        server = access_point.find(q("Server"), ns) if access_point is not None else None
        if server is None:
            raise ConfigError(f"IED {actual_ied_name} does not contain AccessPoint/Server in model file")

        rows: List[Dict[str, Any]] = []
        datasets: List[Dict[str, Any]] = []
        logical_devices = 0
        logical_nodes = 0

        for ldevice in server.findall(q("LDevice"), ns):
            ld_inst = ldevice.get("inst") or "LD0"
            ld_ref = f"{actual_ied_name}{ld_inst}"
            logical_devices += 1
            for ln in list(ldevice.findall(q("LN0"), ns)) + list(ldevice.findall(q("LN"), ns)):
                ln_class = ln.get("lnClass") or "LLN0"
                prefix = ln.get("prefix") or ""
                inst = ln.get("inst") or ""
                ln_name = f"{prefix}{ln_class}{inst}"
                ln_ref = f"{ld_ref}/{ln_name}"
                logical_nodes += 1
                for dataset in ln.findall(q("DataSet"), ns):
                    ds_name = dataset.get("name") or "dataset"
                    members = []
                    for fcda in dataset.findall(q("FCDA"), ns):
                        member_ref = self._fcda_to_reference(actual_ied_name, fcda)
                        if not member_ref:
                            continue
                        members.append({
                            "object_reference": member_ref,
                            "fc": fcda.get("fc") or self._infer_fc_from_reference(member_ref) or "ST",
                        })
                    datasets.append({
                        "name": ds_name,
                        "reference": f"{ln_ref}.${ds_name}",
                        "logical_device": ld_ref,
                        "logical_node": ln_name,
                        "members": members,
                        "source": "scl",
                    })
                for doi in ln.findall(q("DOI"), ns):
                    rows.extend(self._parse_doi_tree(doi, actual_ied_name, ld_ref, ln_name, ns, q, path.name))

        summary = {
            "model_path": str(path),
            "model_type": path.suffix.lower().lstrip(".") or "scl",
            "ied_name": actual_ied_name,
            "logical_device_count": logical_devices,
            "logical_node_count": logical_nodes,
            "object_count": len(rows),
            "dataset_count": len(datasets),
        }
        return rows, datasets, summary

    def _parse_doi_tree(self, doi: ET.Element, ied_name: str, ld_ref: str, ln_name: str, ns: Dict[str, str], q, source_name: str) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        do_name = doi.get("name")
        if not do_name:
            return rows
        base_ref = f"{ld_ref}/{ln_name}.{do_name}"
        for child in list(doi):
            rows.extend(self._parse_scl_value_node(child, base_ref, ld_ref, ln_name, ns, q, source_name))
        if not rows:
            rows.append({
                "object_reference": base_ref,
                "fc": doi.get("fc") or self._infer_fc_from_reference(base_ref) or "ST",
                "tag": do_name,
                "alias": do_name,
                "leaf": do_name,
                "logical_device": ld_ref,
                "logical_node": ln_name,
                "description": None,
                "expected_type": None,
                "source": "scl",
            })
        return rows

    def _parse_scl_value_node(self, node: ET.Element, base_ref: str, ld_ref: str, ln_name: str, ns: Dict[str, str], q, source_name: str) -> List[Dict[str, Any]]:
        tag_name = node.tag.split('}', 1)[-1]
        name = node.get("name")
        if not name:
            return []
        current_ref = f"{base_ref}.{name}"
        if tag_name == "DAI":
            return [{
                "object_reference": current_ref,
                "fc": node.get("fc") or self._infer_fc_from_reference(current_ref) or "ST",
                "tag": name,
                "alias": name,
                "leaf": name,
                "logical_device": ld_ref,
                "logical_node": ln_name,
                "description": None,
                "expected_type": None,
                "source": "scl",
            }]
        rows: List[Dict[str, Any]] = []
        for child in list(node):
            rows.extend(self._parse_scl_value_node(child, current_ref, ld_ref, ln_name, ns, q, source_name))
        if not rows:
            rows.append({
                "object_reference": current_ref,
                "fc": node.get("fc") or self._infer_fc_from_reference(current_ref) or "ST",
                "tag": name,
                "alias": name,
                "leaf": name,
                "logical_device": ld_ref,
                "logical_node": ln_name,
                "description": None,
                "expected_type": None,
                "source": "scl",
            })
        return rows

    def _fcda_to_reference(self, ied_name: str, fcda: ET.Element) -> Optional[str]:
        ld_inst = fcda.get("ldInst")
        ln_class = fcda.get("lnClass")
        if not ld_inst or not ln_class:
            return None
        prefix = fcda.get("prefix") or ""
        ln_inst = fcda.get("lnInst") or ""
        do_name = fcda.get("doName") or ""
        da_name = fcda.get("daName") or ""
        ln_name = f"{prefix}{ln_class}{ln_inst}"
        ref = f"{ied_name}{ld_inst}/{ln_name}"
        if do_name:
            ref += f".{do_name}"
        if da_name:
            ref += f".{da_name}"
        return ref

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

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
        name = exc.__class__.__name__.lower()
        message = str(exc)
        lowered = message.lower()
        if any(marker in lowered for marker in ["timeout", "timed out", "connection lost", "connection reset", "temporarily unavailable"]):
            return {"code": "transient_connection_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}
        if any(marker in lowered for marker in ["access denied", "invalid address", "object does not exist", "service not supported"]):
            return {"code": "read_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}
        if "config" in name:
            return {"code": "config_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}
        return {"code": "connector_error", "message": message, "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}

    def _dry_run_record(self, item: Dict[str, Any], index: int) -> Dict[str, Any]:
        return {
            "object_reference": item.get("object_reference"),
            "fc": item.get("fc"),
            "tag": item.get("tag"),
            "logical_device": item.get("logical_device"),
            "logical_node": item.get("logical_node"),
            "description": item.get("description"),
            "value": index,
            "value_type": item.get("expected_type") or "int",
            "mms_type": "integer",
            "quality": "good",
            "timestamp": self.now_iso(),
            "resolution_source": item.get("resolution_source"),
        }

    def _value_matches_expected_type(self, value: Any, expected_type: str) -> bool:
        if expected_type == "bool":
            return isinstance(value, bool)
        if expected_type in {"int", "integer"}:
            return isinstance(value, int) and not isinstance(value, bool)
        if expected_type in {"float", "number", "double"}:
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        if expected_type in {"str", "string"}:
            return isinstance(value, str)
        if expected_type in {"list", "array"}:
            return isinstance(value, list)
        if expected_type in {"dict", "object"}:
            return isinstance(value, dict)
        return True

    def _infer_fc_from_reference(self, ref: str) -> Optional[str]:
        lowered = ref.lower()
        if any(token in lowered for token in [".stval", ".q", ".t", ".mod."]):
            return "ST"
        if any(token in lowered for token in [".mag.", ".cval.", ".phs", ".w."]):
            return "MX"
        if any(token in lowered for token in ["setmag", ".sp", ".ctl", ".oper"]):
            return "SP"
        return None

    def _extract_logical_device(self, object_reference: str) -> Optional[str]:
        if "/" not in object_reference:
            return None
        return object_reference.split("/", 1)[0]

    def _extract_logical_node(self, object_reference: str) -> Optional[str]:
        if "/" not in object_reference:
            return None
        tail = object_reference.split("/", 1)[1]
        return tail.split(".", 1)[0]

    def _catalog_aliases(self, row: Dict[str, Any]) -> Iterable[str]:
        for key in [
            row.get("object_reference"),
            row.get("tag"),
            row.get("alias"),
            row.get("leaf"),
        ]:
            if key:
                yield str(key)

    def _catalog_key(self, value: str, *, case_sensitive: Optional[bool] = None) -> str:
        sensitive = bool(self.config.get("catalog_case_sensitive", False)) if case_sensitive is None else bool(case_sensitive)
        return value if sensitive else value.lower()

    def _normalize_fc(self, value: Any) -> str:
        fc = str(value or "ST").strip().upper()
        if fc not in self.VALID_FC:
            raise ConfigError(f"fc must be one of: {', '.join(sorted(self.VALID_FC))}")
        return fc

    def _coerce_request_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip()]
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return [str(item) for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
            return [item.strip() for item in value.split(",") if item.strip()]
        raise ConfigError("Expected a list or JSON array string")

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "y", "on"}:
                return True
            if lowered in {"0", "false", "no", "n", "off", ""}:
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

    def _sanitize_for_log(self, value: Any) -> Any:
        sensitive = {"password", "private_key", "tls_private_key", "tls_password", "token"}
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                out[key] = "***" if str(key).lower() in sensitive and item else self._sanitize_for_log(item)
            return out
        if isinstance(value, list):
            return [self._sanitize_for_log(v) for v in value]
        return value


class PyIEC61850Bridge:
    """Thin runtime bridge over pyiec61850/libiec61850.

    The connector uses this bridge so unit tests can inject a fake bridge while
    the production path uses the real pyiec61850 module when installed.
    """

    IED_ERROR_MAP = {
        0: None,
        10: TransientConnectionError,
        11: ReadError,
        12: ReadError,
        13: ReadError,
        20: ReadError,
        21: ReadError,
        22: ReadError,
        23: ReadError,
        24: ReadError,
        98: TransientConnectionError,
        99: PermanentConnectionError,
    }

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = dict(config)
        self.iec = self._import_pyiec61850()
        self.connection = None

    def describe(self) -> Dict[str, Any]:
        return {
            "runtime": "python",
            "library": "pyiec61850",
            "host": self.config.get("host"),
            "port": self.config.get("port"),
            "transport_security": self.config.get("transport_security"),
        }

    def connect(self) -> bool:
        if self.connection is not None:
            self.close()
        create = getattr(self.iec, "IedConnection_create", None)
        if create is None:
            raise ConfigError("pyiec61850 does not expose IedConnection_create")
        self.connection = create()
        if self.config.get("local_ip_address") and hasattr(self.iec, "IedConnection_setLocalAddress"):
            self.iec.IedConnection_setLocalAddress(self.connection, self.config["local_ip_address"], int(self.config.get("local_port") or 0))
        if hasattr(self.iec, "IedConnection_setConnectTimeout"):
            self.iec.IedConnection_setConnectTimeout(self.connection, int(float(self.config.get("connect_timeout_seconds", 5.0)) * 1000))
        if hasattr(self.iec, "IedConnection_setRequestTimeout"):
            self.iec.IedConnection_setRequestTimeout(self.connection, int(float(self.config.get("request_timeout_seconds", self.config.get("timeout_seconds", 12.0))) * 1000))
        connect_fn = getattr(self.iec, "IedConnection_connect", None)
        if connect_fn is None:
            raise ConfigError("pyiec61850 does not expose IedConnection_connect")
        error = connect_fn(self.connection, self.config["host"], int(self.config.get("port") or 102))
        self._raise_for_error(error, operation="connect")
        return True

    def close(self) -> None:
        if self.connection is None:
            return
        try:
            if hasattr(self.iec, "IedConnection_close"):
                self.iec.IedConnection_close(self.connection)
        finally:
            if hasattr(self.iec, "IedConnection_destroy"):
                self.iec.IedConnection_destroy(self.connection)
            self.connection = None

    def get_state(self) -> Any:
        getter = getattr(self.iec, "IedConnection_getState", None)
        if getter is None or self.connection is None:
            return None
        return getter(self.connection)

    def list_logical_devices(self, limit: int = 50) -> List[str]:
        getter = getattr(self.iec, "IedConnection_getLogicalDeviceList", None)
        if getter is None:
            return []
        linked = getter(self.connection)
        return self._linked_list_to_strings(linked, limit=limit)

    def list_server_files(self, limit: int = 20) -> List[str]:
        getter = getattr(self.iec, "IedConnection_getServerDirectory", None)
        if getter is None:
            return []
        linked = getter(self.connection, True)
        return self._linked_list_to_strings(linked, limit=limit)

    def list_logical_nodes(self, logical_device: str, limit: int = 50) -> List[str]:
        getter = getattr(self.iec, "IedConnection_getLogicalDeviceDirectory", None)
        if getter is None:
            return []
        linked = getter(self.connection, logical_device)
        children = self._linked_list_to_strings(linked, limit=limit)
        return [f"{logical_device}/{name}" if "/" not in str(name) else str(name) for name in children]

    def list_data_objects(self, logical_node_reference: str, limit: int = 50) -> List[str]:
        getter = getattr(self.iec, "IedConnection_getLogicalNodeDirectory", None)
        acsi = getattr(self.iec, "ACSI_CLASS_DATA_OBJECT", None)
        if getter is None or acsi is None:
            return []
        linked = getter(self.connection, logical_node_reference, acsi)
        return self._linked_list_to_strings(linked, limit=limit)

    def read_object(self, object_reference: str, fc: str) -> Dict[str, Any]:
        read_fn = getattr(self.iec, "IedConnection_readObject", None)
        if read_fn is None:
            raise ConfigError("pyiec61850 does not expose IedConnection_readObject")
        fc_value = self._resolve_fc_enum(fc)
        result = read_fn(self.connection, object_reference, fc_value)
        value, error = self._split_result_and_error(result)
        self._raise_for_error(error, operation="read", object_reference=object_reference, fc=fc)
        return self._decode_mms_value(value)

    def _resolve_fc_enum(self, fc: str):
        attr = f"IEC61850_FC_{str(fc).upper()}"
        value = getattr(self.iec, attr, None)
        if value is None:
            raise ConfigError(f"pyiec61850 is missing FC enum {attr}")
        return value

    def _split_result_and_error(self, result: Any) -> Tuple[Any, Any]:
        if isinstance(result, tuple):
            if len(result) == 2:
                return result[0], result[1]
            if len(result) >= 1:
                return result[0], None
        return result, None

    def _decode_mms_value(self, value: Any) -> Dict[str, Any]:
        if value is None:
            return {"value": None, "value_type": None, "mms_type": None, "quality": None, "timestamp": None}
        type_string = None
        if hasattr(self.iec, "MmsValue_getTypeString"):
            try:
                type_string = self.iec.MmsValue_getTypeString(value)
            except Exception:
                type_string = None
        lowered = str(type_string or "").lower()
        decoded: Any
        try:
            if "bool" in lowered and hasattr(self.iec, "MmsValue_getBoolean"):
                decoded = bool(self.iec.MmsValue_getBoolean(value))
            elif any(marker in lowered for marker in ["int", "integer", "unsigned"]) and hasattr(self.iec, "MmsValue_toInt64"):
                decoded = int(self.iec.MmsValue_toInt64(value))
            elif any(marker in lowered for marker in ["float", "real"]) and hasattr(self.iec, "MmsValue_toDouble"):
                decoded = float(self.iec.MmsValue_toDouble(value))
            elif any(marker in lowered for marker in ["visible-string", "string", "mmsstring"]):
                decoded = self._buffer_string(value)
            elif "bit-string" in lowered and hasattr(self.iec, "MmsValue_getBitStringAsInteger"):
                decoded = int(self.iec.MmsValue_getBitStringAsInteger(value))
            elif "utc" in lowered and hasattr(self.iec, "MmsValue_getUtcTimeInMs"):
                decoded = int(self.iec.MmsValue_getUtcTimeInMs(value))
            else:
                decoded = self._buffer_string(value)
        except Exception:
            decoded = self._buffer_string(value)
        python_type = type(decoded).__name__ if decoded is not None else None
        return {"value": decoded, "value_type": python_type, "mms_type": type_string, "quality": None, "timestamp": None}

    def _buffer_string(self, value: Any) -> str:
        printer = getattr(self.iec, "MmsValue_printToBuffer", None)
        if printer is None:
            return str(value)
        try:
            rendered = printer(value, 4096)
            return str(rendered)
        except Exception:
            return str(value)

    def _linked_list_to_strings(self, linked: Any, *, limit: int) -> List[str]:
        if linked is None:
            return []
        size_fn = getattr(self.iec, "LinkedList_size", None)
        get_fn = getattr(self.iec, "LinkedList_get", None)
        to_char = getattr(self.iec, "toCharP", None)
        if size_fn is not None and get_fn is not None:
            try:
                size = int(size_fn(linked))
                out = []
                for index in range(min(size, limit)):
                    item = get_fn(linked, index)
                    if to_char is not None:
                        try:
                            item = to_char(item)
                        except Exception:
                            pass
                    out.append(str(item))
                return out
            finally:
                self._destroy_linked_list(linked)
        out = []
        current = linked
        steps = 0
        try:
            while current is not None and steps < limit:
                data = getattr(current, "data", None)
                if to_char is not None:
                    try:
                        data = to_char(data)
                    except Exception:
                        pass
                if data is not None:
                    out.append(str(data))
                current = getattr(current, "next", None)
                steps += 1
            return out
        finally:
            self._destroy_linked_list(linked)

    def _destroy_linked_list(self, linked: Any) -> None:
        destroy = getattr(self.iec, "LinkedList_destroy", None)
        if destroy is not None:
            try:
                destroy(linked)
            except Exception:
                pass

    def _raise_for_error(self, error: Any, *, operation: str, object_reference: Optional[str] = None, fc: Optional[str] = None) -> None:
        if error in (None, 0):
            return
        exc_cls = self.IED_ERROR_MAP.get(error)
        details = {"operation": operation, "error_code": error}
        if object_reference:
            details["object_reference"] = object_reference
        if fc:
            details["fc"] = fc
        if exc_cls is None:
            raise ConnectorError(f"IEC 61850 operation failed with error code {error}", details=details)
        raise exc_cls(f"IEC 61850 {operation} failed with error code {error}", details=details)

    def _import_pyiec61850(self):
        try:
            import pyiec61850 as iec  # type: ignore
            return iec
        except Exception as exc:
            raise ConfigError("pyiec61850 is required for live IEC 61850/MMS connectivity") from exc

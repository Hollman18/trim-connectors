from __future__ import annotations

import importlib
import logging
import sys
import time
from typing import Any, Dict, List, Sequence

from core.base_connector import BaseConnector
from core.errors import ConfigError, PermanentConnectionError


logger = logging.getLogger(__name__)


class EtherNetIPConnector(BaseConnector):
    connector_id = "ethernet_ip"
    auth_type = "ip_port"
    category = "ot"

    DEFAULT_PORT = 44818
    DEFAULT_TAG = "MyTag"
    DEFAULT_TAG_DISCOVER_LIMIT = 50
    DEFAULT_MAX_READ_TAGS = 32
    SUPPORTED_PYCOMM3_PYTHON_MAX = (3, 10)
    SUPPORTED_DOMAINS = {"raw", "production", "maintenance", "energy", "quality"}

    def __init__(self) -> None:
        super().__init__()
        self.connection_path: str | None = None
        self._last_config: Dict[str, Any] = {}
        self._config: Dict[str, Any] = {}
        self._driver_version: str | None = None
        self._runtime_warning: Dict[str, Any] | None = None
        self._last_connect_error: Dict[str, Any] | None = None
        self._preflight_summary: Dict[str, Any] | None = None

    def _load_pycomm3(self):
        try:
            module = importlib.import_module("pycomm3")
            self._driver_version = getattr(module, "__version__", "unknown")
            return module
        except ImportError as exc:
            raise PermanentConnectionError(
                "pycomm3 is not installed; install requirements/ot.txt to enable EtherNet/IP",
                details={"dependency": "pycomm3"},
            ) from exc

    def _coerce_int(self, value: Any, *, field: str, default: int | None = None, minimum: int | None = None, maximum: int | None = None) -> int:
        if value in (None, ""):
            if default is None:
                raise ConfigError(f"{field} is required")
            value = default
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and parsed > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return parsed

    def _coerce_bool(self, value: Any, *, field: str, default: bool | None = None) -> bool:
        if value in (None, ""):
            if default is None:
                raise ConfigError(f"{field} is required")
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            if value in (0, 1):
                return bool(value)
            raise ConfigError(f"{field} must be a boolean")
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"true", "1", "yes", "y", "on"}:
                return True
            if normalized in {"false", "0", "no", "n", "off"}:
                return False
        raise ConfigError(f"{field} must be a boolean")

    def _normalize_domain(self, value: Any, *, default: str = "raw") -> str:
        domain = str(value or default).strip().lower()
        if domain not in self.SUPPORTED_DOMAINS:
            raise ConfigError("domain must be one of: raw, production, maintenance, energy, quality")
        return domain

    def _validate_runtime(self) -> Dict[str, Any] | None:
        current = sys.version_info[:3]
        supported = self.SUPPORTED_PYCOMM3_PYTHON_MAX
        if current[:2] <= supported:
            return None
        return {
            "code": "runtime_compatibility_risk",
            "message": (
                "pycomm3 upstream documents official support only through Python "
                f"{supported[0]}.{supported[1]}; current runtime is {current[0]}.{current[1]}.{current[2]}"
            ),
            "details": {
                "runtime_python": f"{current[0]}.{current[1]}.{current[2]}",
                "pycomm3_supported_max_python": f"{supported[0]}.{supported[1]}",
            },
        }

    def _stack_risk_metadata(self) -> Dict[str, Any]:
        risk: Dict[str, Any] = {
            "library": "pycomm3",
            "status": "guarded",
            "active_development": False,
            "critical_systems_warning": True,
            "summary": (
                "pycomm3 is still the most practical Logix option here, but upstream is inactive, "
                "documents support only through Python 3.10, and explicitly says it should not be solely "
                "relied upon for critical systems"
            ),
        }
        if self._driver_version:
            risk["driver_version"] = self._driver_version
        if self._runtime_warning:
            risk["runtime_warning"] = self._runtime_warning
        return risk

    def _alternative_assessment(self) -> Dict[str, Any]:
        return {
            "primary": "pycomm3",
            "has_clear_drop_in_replacement": False,
            "summary": (
                "There is no clearly superior drop-in replacement for Logix tag upload + multi-tag reads in the current Python stack"
            ),
            "candidates": [
                {
                    "name": "pylogix",
                    "fit": "partial",
                    "assessment": (
                        "Reasonable for basic Rockwell reads/writes and still active, but not a clear drop-in replacement for this connector's current "
                        "Logix-centric tag catalog/upload behaviour"
                    ),
                },
                {
                    "name": "cpppo",
                    "fit": "partial",
                    "assessment": (
                        "Useful as a lower-level EtherNet/IP/CIP toolkit and simulator, but not a practical drop-in substitute for Trim's current Logix tag workflow"
                    ),
                },
            ],
            "recommendation": (
                "Keep pycomm3 for now, document the risk explicitly, and only revisit a swap if Trim narrows scope to a smaller read model that pylogix or a lower-level CIP client can support cleanly"
            ),
        }

    def _maturity_assessment(self) -> Dict[str, Any]:
        evidence = [
            "implemented connector with structured connect/test/read/discover flows",
            "local unit tests covering dry-run, validation, partial reads, reconnect, dependency failure, discover caveats, and runtime-facing metadata",
            "schema validation passes locally",
            "dry-run connector execution passes locally",
        ]
        missing = [
            "lab validation against a real or simulated Logix-family PLC with evidence stored in repo",
            "field validation against target PLC family/firmware",
            "runtime validation on an officially supported pycomm3 Python version when host runs newer Python",
        ]
        assessment: Dict[str, Any] = {
            "status": "implemented-v2-hardened",
            "evidence_level": "local-only",
            "ready_for_lab_claim": False,
            "ready_for_field_claim": False,
            "structural_risk_open": True,
            "primary_blockers": [
                "pycomm3 is inactive upstream and explicitly not positioned as sole basis for critical systems",
                "no clearly superior drop-in replacement exists for the current Logix-focused scope",
                "no repository evidence proves behaviour against a real PLC or plant network",
            ],
            "evidence": evidence,
            "missing_evidence": missing,
            "summary": (
                "Local hardening is strong enough for implemented-v2-hardened, but not enough for lab-tested because the dependency stack remains guarded and no real PLC validation evidence exists"
            ),
        }
        if self._runtime_warning:
            assessment["runtime_supported_by_upstream"] = False
            assessment["runtime_gap"] = self._runtime_warning
        else:
            assessment["runtime_supported_by_upstream"] = True
        return assessment

    def _extract_host_from_path(self, path: str) -> str:
        base = path.split("/", 1)[0].strip()
        return base or "unknown"

    def _build_connection_path(self, config: Dict[str, Any]) -> str:
        path = str(config.get("path") or "").strip()
        if path:
            return path

        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("host is required when path is not provided")

        slot = config.get("slot")
        if slot in (None, ""):
            return host
        return f"{host}/{self._coerce_int(slot, field='slot', minimum=0)}"

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        host = str(config.get("host") or "").strip()
        path = str(config.get("path") or "").strip()
        if not host and not path:
            raise ConfigError("host or path is required")

        timeout_seconds = self._coerce_int(
            config.get("timeout_seconds"),
            field="timeout_seconds",
            default=self.timeout_seconds,
            minimum=1,
            maximum=300,
        )
        port = self._coerce_int(
            config.get("port"),
            field="port",
            default=self.DEFAULT_PORT,
            minimum=1,
            maximum=65535,
        )
        max_read_tags = self._coerce_int(
            config.get("max_read_tags"),
            field="max_read_tags",
            default=self.DEFAULT_MAX_READ_TAGS,
            minimum=1,
            maximum=256,
        )

        normalized = dict(config)
        if host:
            normalized["host"] = host
        if path:
            normalized["path"] = path
        normalized["vendor"] = str(config.get("vendor") or "rockwell").strip() or "rockwell"
        normalized["timeout_seconds"] = timeout_seconds
        normalized["port"] = port
        normalized["max_read_tags"] = max_read_tags

        if config.get("slot") not in (None, ""):
            normalized["slot"] = self._coerce_int(config.get("slot"), field="slot", minimum=0, maximum=255)

        for field in ("init_tags", "init_program_tags", "dry_run"):
            if field in normalized:
                normalized[field] = self._coerce_bool(normalized[field], field=field)
        normalized.setdefault("init_tags", True)
        normalized.setdefault("init_program_tags", True)
        normalized.setdefault("dry_run", False)

        if "tag_namespace_filter" in normalized:
            normalized["tag_namespace_filter"] = str(normalized.get("tag_namespace_filter") or "")
        else:
            normalized["tag_namespace_filter"] = ""

        return normalized

    def _client_timeout(self, client: Any, timeout_seconds: int) -> None:
        for attr in ("socket_timeout", "timeout"):
            try:
                if hasattr(client, attr):
                    setattr(client, attr, timeout_seconds)
            except Exception:
                logger.debug("Unable to set pycomm3 %s=%s", attr, timeout_seconds, exc_info=True)

    def _source_from_config(self, config: Dict[str, Any], *, extra: Dict[str, Any] | None = None) -> Dict[str, Any]:
        timeout_seconds = self._coerce_int(config.get("timeout_seconds"), field="timeout_seconds", default=self.timeout_seconds, minimum=1)
        port = self._coerce_int(config.get("port"), field="port", default=self.DEFAULT_PORT, minimum=1, maximum=65535)
        connection_path = self.connection_path or str(config.get("path") or "").strip() or self._build_connection_path(config)
        host = str(config.get("host") or "").strip() or self._extract_host_from_path(connection_path)
        base_extra = {
            "port": port,
            "path": connection_path,
            "timeout_seconds": timeout_seconds,
            "max_read_tags": self._coerce_int(
                config.get("max_read_tags"),
                field="max_read_tags",
                default=self.DEFAULT_MAX_READ_TAGS,
                minimum=1,
                maximum=256,
            ),
        }
        if config.get("slot") not in (None, ""):
            base_extra["slot"] = self._coerce_int(config.get("slot"), field="slot", minimum=0)
        if self._driver_version:
            base_extra["driver_version"] = self._driver_version
        if self._runtime_warning:
            base_extra["runtime_warning"] = self._runtime_warning
        if extra:
            base_extra.update(extra)
        return self.source(
            host=host,
            source_type="plc",
            vendor=config.get("vendor", "rockwell"),
            extra=base_extra,
        )

    def _normalize_exception(self, exc: Exception, *, fallback_code: str = "exception") -> tuple[str, Dict[str, Any]]:
        message = str(exc) or exc.__class__.__name__
        details = {
            "exception_type": exc.__class__.__name__,
        }
        code = getattr(exc, "code", None) or fallback_code
        lower = message.lower()
        if isinstance(exc, ConfigError):
            code = "config_error"
        elif "timeout" in lower or "timed out" in lower:
            code = "timeout"
        elif "not connected" in lower:
            code = "not_connected"
        elif "tag doesn't exist" in lower or "does not exist" in lower:
            code = "tag_not_found"
        elif "pycomm3 is not installed" in lower:
            code = "dependency_missing"
        elif "communication error" in lower or "failed to open a connection" in lower:
            code = "connect_failed"
        elif "socket" in lower or "broken pipe" in lower or "connection reset" in lower:
            code = "connect_failed"
        details.update(getattr(exc, "details", None) or {})
        return code, details

    def _extract_plc_info(self) -> Dict[str, Any]:
        client = self.client
        info = getattr(client, "info", {}) or {}
        revision = info.get("revision") or {}
        return {
            "product_name": info.get("product_name") or info.get("device_type"),
            "product_type": info.get("product_type"),
            "vendor": info.get("vendor"),
            "serial": info.get("serial"),
            "name": info.get("name") or getattr(client, "name", None),
            "keyswitch": info.get("keyswitch"),
            "revision": revision,
        }

    def _build_preflight_summary(self, *, mode: str) -> Dict[str, Any]:
        config = self._config or self._last_config or {}
        host = str(config.get("host") or self._extract_host_from_path(self.connection_path or "")).strip() or "unknown"
        summary: Dict[str, Any] = {
            "mode": mode,
            "executed": True,
            "host": host,
            "port": self._coerce_int(config.get("port"), field="port", default=self.DEFAULT_PORT, minimum=1, maximum=65535),
            "connection_path": self.connection_path or str(config.get("path") or "").strip() or None,
            "transport": "tcp/44818",
            "route_kind": "explicit_path" if config.get("path") else "host_slot",
            "slot": config.get("slot"),
            "init_tags": bool(config.get("init_tags", True)),
            "init_program_tags": bool(config.get("init_program_tags", True)),
            "tag_namespace_filter": str(config.get("tag_namespace_filter") or ""),
            "max_read_tags": self._coerce_int(config.get("max_read_tags"), field="max_read_tags", default=self.DEFAULT_MAX_READ_TAGS, minimum=1, maximum=256),
            "driver": "pycomm3",
            "driver_version": self._driver_version,
            "runtime_warning": self._runtime_warning,
            "stack_status": "guarded",
            "dry_run": bool(config.get("dry_run", False)),
            "connected": bool(self.connected),
            "tag_catalog_loaded": False,
            "tag_count": 0,
            "notes": [
                "Preflight is runtime-facing/advisory, not field certification.",
                "Real behaviour still depends on PLC family, firmware, route and permissions.",
            ],
        }
        if self.client is not None:
            tags = getattr(self.client, "tags", {}) or {}
            summary["tag_catalog_loaded"] = bool(tags)
            summary["tag_count"] = len(tags)
            info = self._extract_plc_info()
            for key in ("product_name", "product_type", "vendor", "serial", "name", "keyswitch", "revision"):
                if info.get(key) is not None:
                    summary[key] = info[key]
        if self._last_connect_error:
            summary["last_connect_error"] = dict(self._last_connect_error)
        return summary

    def _normalize_tag_result(self, result: Any) -> tuple[List[dict], List[dict]]:
        results = result if isinstance(result, list) else [result]
        records: List[dict] = []
        errors: List[dict] = []
        for item in results:
            if item is None:
                record = {
                    "name": None,
                    "tag": None,
                    "requested_tag": None,
                    "value": None,
                    "type": None,
                    "quality": "bad",
                    "ok": False,
                    "error": "empty response from driver",
                }
                errors.append({"tag": None, "message": record["error"], "code": "empty_response"})
                records.append(record)
                continue

            tag_name = getattr(item, "tag", None)
            value = getattr(item, "value", None)
            data_type = getattr(item, "type", None)
            error = getattr(item, "error", None)
            ok = error is None and value is not None
            record = {
                "name": tag_name,
                "tag": tag_name,
                "requested_tag": tag_name,
                "value": value,
                "type": data_type,
                "quality": "good" if ok else "bad",
                "ok": ok,
            }
            if error:
                error_code, _details = self._normalize_exception(Exception(str(error)), fallback_code="tag_read_error")
                record["error"] = error
                errors.append({"tag": tag_name, "message": error, "code": error_code})
            elif value is None:
                record["error"] = "tag returned no value"
                errors.append({"tag": tag_name, "message": record["error"], "code": "empty_value"})
            records.append(record)
        return records, errors

    def _normalize_tags(self, query: Dict[str, Any]) -> List[str]:
        raw_tags = query.get("tags")
        if raw_tags is None:
            tag = str(query.get("tag") or self.DEFAULT_TAG).strip()
            tags: List[str] = [tag]
        elif isinstance(raw_tags, str):
            tags = [raw_tags.strip()]
        elif isinstance(raw_tags, Sequence):
            tags = [str(tag).strip() for tag in raw_tags if str(tag).strip()]
        else:
            raise ConfigError("tags must be a string or list of strings")

        tags = [tag for tag in tags if tag]
        if not tags:
            raise ConfigError("At least one tag must be provided")

        unique_tags: List[str] = []
        seen: set[str] = set()
        for tag in tags:
            if tag in seen:
                continue
            seen.add(tag)
            unique_tags.append(tag)

        max_read_tags = self._coerce_int(
            self._last_config.get("max_read_tags"),
            field="max_read_tags",
            default=self.DEFAULT_MAX_READ_TAGS,
            minimum=1,
            maximum=256,
        )
        if len(unique_tags) > max_read_tags:
            raise ConfigError(f"Too many tags requested; max_read_tags={max_read_tags}")
        return unique_tags

    def _metadata_base(self, tags: List[str] | None = None, *, domain: str = "raw") -> Dict[str, Any]:
        metadata: Dict[str, Any] = {
            "domain": domain,
            "connection_path": self.connection_path,
            "driver_version": self._driver_version,
            "preflight_summary": self._preflight_summary or self._build_preflight_summary(mode="dry_run" if self._config.get("dry_run") else "live"),
            "stack_risk": self._stack_risk_metadata(),
            "library_alternatives": self._alternative_assessment(),
            "maturity": self._maturity_assessment(),
        }
        if tags is not None:
            metadata.update({
                "requested_tags": tags,
                "tag_count": len(tags),
                "read_mode": "single" if len(tags) == 1 else "multi",
            })
        if self._runtime_warning:
            metadata["runtime_warning"] = self._runtime_warning
        return metadata

    def _classify_item_errors(self, item_errors: List[dict]) -> str:
        if not item_errors:
            return "read_error"
        codes = {str(item.get("code") or self._normalize_exception(Exception(str(item.get("message") or "")), fallback_code="read_error")[0]) for item in item_errors}
        if len(codes) == 1:
            return next(iter(codes))
        if "timeout" in codes:
            return "timeout"
        if "connect_failed" in codes:
            return "connect_failed"
        if "tag_not_found" in codes:
            return "tag_not_found"
        return "read_error"

    def _read_with_optional_reconnect(self, tags: List[str]):
        try:
            return self.with_retry(lambda: self.client.read(*tags))
        except Exception as exc:
            code, _details = self._normalize_exception(exc, fallback_code="read_error")
            if code not in {"connect_failed", "timeout", "not_connected"} or not self._last_config:
                raise
            logger.warning("EtherNet/IP read failed, reconnecting once: %s", exc)
            self.disconnect()
            if not self.connect(self._last_config):
                raise exc
            return self.with_retry(lambda: self.client.read(*tags))

    def _supported_query_summary(self) -> Dict[str, Any]:
        return {
            "fields": ["tag", "tags", "domain", "dry_run"],
            "tag_forms": [
                "MyTag",
                "MyTimer.ACC",
                "Program:MainProgram.Counter",
            ],
            "notes": [
                "Use tag for a single read or tags for a bounded multi-tag read.",
                "No write/browse claim is made here; discover reflects cached controller tag catalog only when available.",
            ],
        }

    def connect(self, config: dict) -> bool:
        try:
            pre_resolved = dict(config)
            if not pre_resolved.get("host") and pre_resolved.get("path"):
                pre_resolved["host"] = self._extract_host_from_path(str(pre_resolved.get("path") or ""))
            config = self.resolve_config(pre_resolved)
            config = self._validate_config(config)
            self.require(config, ["host"] if not config.get("path") else [])
            self.timeout_seconds = config["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = float(self.timeout_seconds)
            self.connection_path = self._build_connection_path(config)
            self._runtime_warning = self._validate_runtime()
            self._last_config = dict(config)
            self._config = dict(config)
            self._last_connect_error = None
            self._source_from_config(config)

            if config.get("dry_run", False):
                self.client = None
                self.connected = True
                self._preflight_summary = self._build_preflight_summary(mode="dry_run")
                return True

            pycomm3 = self._load_pycomm3()
            init_tags = bool(config.get("init_tags", True))
            init_program_tags = bool(config.get("init_program_tags", True))
            tag_namespace_filter = str(config.get("tag_namespace_filter", "") or "")

            client = pycomm3.LogixDriver(
                self.connection_path,
                init_tags=init_tags,
                init_program_tags=init_program_tags,
                tag_namespace_filter=tag_namespace_filter,
            )
            self._client_timeout(client, self.timeout_seconds)
            result, _meta = self.with_retry(lambda: bool(client.open()))
            if not result:
                raise PermanentConnectionError("EtherNet/IP open returned False")
            self.client = client
            self.connected = True
            self._source_from_config(config)
            self._preflight_summary = self._build_preflight_summary(mode="live")
            return True
        except Exception as exc:
            logger.warning("EtherNet/IP connect failed: %s", exc)
            code, details = self._normalize_exception(exc, fallback_code="connect_failed")
            self._last_connect_error = {
                "code": code,
                "message": str(exc),
                "details": details,
            }
            self.connected = False
            self.client = None
            self._preflight_summary = self._build_preflight_summary(mode="live" if not config.get("dry_run", False) else "dry_run")
            return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="rockwell")
        try:
            tags = self._normalize_tags(query)
            domain = self._normalize_domain(query.get("domain"), default="raw")
            metadata = self._metadata_base(tags, domain=domain)

            if query.get("dry_run", False):
                records = [
                    {
                        "name": tag_name,
                        "tag": tag_name,
                        "requested_tag": tag_name,
                        "value": index + 1,
                        "type": "DINT",
                        "quality": "simulated",
                        "ok": True,
                    }
                    for index, tag_name in enumerate(tags)
                ]
                metadata.update({
                    "mode": "dry_run",
                    "record_count": len(records),
                    "ok_count": len(records),
                    "error_count": 0,
                    "query_support": self._supported_query_summary(),
                })
                return self.ok(source, domain, records, metadata, time.time() - start)

            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start, code="not_connected", details={"preflight_summary": metadata.get("preflight_summary")})

            result, retry_meta = self._read_with_optional_reconnect(tags)
            records, item_errors = self._normalize_tag_result(result)
            response_metadata = {
                **metadata,
                **retry_meta,
                **self._extract_plc_info(),
                "mode": "live",
                "record_count": len(records),
                "ok_count": len([record for record in records if record.get("ok")]),
                "error_count": len(item_errors),
                "query_support": self._supported_query_summary(),
            }

            if item_errors and len(item_errors) == len(records):
                first_error = item_errors[0]["message"]
                return self.fail(
                    source,
                    first_error,
                    time.time() - start,
                    code=self._classify_item_errors(item_errors),
                    details={"tag_errors": item_errors, "records": records, "metadata": response_metadata},
                )
            if item_errors:
                return self.partial(
                    source,
                    domain,
                    records,
                    response_metadata,
                    time.time() - start,
                    error={
                        "code": "partial_read_error",
                        "message": "Some tags could not be read",
                        "details": {"tag_errors": item_errors},
                    },
                )
            return self.ok(source, domain, records, response_metadata, time.time() - start)
        except Exception as exc:
            code, details = self._normalize_exception(exc, fallback_code="read_error")
            return self.fail(source, str(exc), time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(vendor="rockwell")
        try:
            if not self.connected:
                message = "Connection test failed"
                details = self._last_connect_error or {}
                if details.get("message"):
                    message = details["message"]
                error_details = dict(details.get("details") or {})
                error_details["preflight_summary"] = self._preflight_summary or self._build_preflight_summary(mode="live")
                return self.fail(source, message, time.time() - start, code=details.get("code", "connect_failed"), details=error_details)

            metadata = {
                **self._metadata_base(),
                **({"tag_count": len(getattr(self.client, "tags", {}) or {})} if self.client is not None else {}),
                **(self._extract_plc_info() if self.client is not None else {}),
                "query_support": self._supported_query_summary(),
            }

            if self.client is None:
                return self.ok(source, "raw", [{"test": "connected", "mode": "dry_run"}], {**metadata, "mode": "dry_run"}, time.time() - start)

            records = [{
                "test": "connected",
                "connection_path": self.connection_path,
                "product_name": metadata.get("product_name"),
                "name": metadata.get("name"),
                "keyswitch": metadata.get("keyswitch"),
            }]
            return self.ok(source, "raw", records, {**metadata, "mode": "live"}, time.time() - start)
        except Exception as exc:
            code, details = self._normalize_exception(exc, fallback_code="connect_failed")
            return self.fail(source, str(exc), time.time() - start, code=code, details=details)

    def discover(self) -> list:
        source = self._last_source or self.source(vendor="rockwell")
        caveats: List[dict] = [
            {
                "type": "preflight",
                "scope": "runtime_preflight",
                "summary": self._preflight_summary or self._build_preflight_summary(mode="dry_run" if self._config.get("dry_run") else "live"),
            },
            {
                "type": "stack_risk",
                **self._stack_risk_metadata(),
            },
            {
                "type": "alternatives",
                **self._alternative_assessment(),
            },
            {
                "type": "maturity",
                **self._maturity_assessment(),
            },
            {
                "type": "query_support",
                **self._supported_query_summary(),
            },
        ]
        if self._runtime_warning:
            caveats.append({"type": "warning", **self._runtime_warning})

        if not self.connected or not self.client:
            return caveats + [
                {
                    "type": "hint",
                    "message": "Connect first to discover controller tags or device metadata",
                },
                {
                    "type": "network",
                    "service": "list_identity",
                    "supported_by_library": True,
                    "note": "pycomm3 can broadcast-discover EtherNet/IP devices on the local subnet only; it is not a routed plant-wide inventory sweep",
                },
                {
                    "type": "limitation",
                    "message": "Tag discovery depends on controller permissions, online upload support, and pycomm3 compatibility with the target PLC/firmware",
                },
                {
                    "type": "limitation",
                    "message": "This connector is optimized for Logix-family tag reads, not for exhaustive EtherNet/IP asset discovery across mixed vendors",
                },
            ]

        tags = getattr(self.client, "tags", {}) or {}
        info = self._extract_plc_info()
        items: List[dict] = caveats + [
            {
                "type": "controller",
                "host": source.get("host"),
                "path": self.connection_path,
                **{k: v for k, v in info.items() if v is not None},
                "tag_count": len(tags),
                "discover_scope": "cached_uploaded_tag_catalog",
            }
        ]
        for tag_name, tag_info in list(tags.items())[: self.DEFAULT_TAG_DISCOVER_LIMIT]:
            items.append(
                {
                    "type": "tag",
                    "tag": tag_name,
                    "name": tag_name,
                    "data_type": tag_info.get("data_type_name") or tag_info.get("data_type"),
                    "tag_type": tag_info.get("tag_type"),
                    "dimensions": tag_info.get("dimensions"),
                    "external_access": tag_info.get("external_access"),
                }
            )
        if len(tags) > self.DEFAULT_TAG_DISCOVER_LIMIT:
            items.append(
                {
                    "type": "summary",
                    "message": f"Discovery truncated to first {self.DEFAULT_TAG_DISCOVER_LIMIT} tags",
                    "total_tags": len(tags),
                }
            )
        return items

    def disconnect(self) -> None:
        client = self.client
        try:
            if client is not None and hasattr(client, "close"):
                client.close()
        except Exception:
            logger.debug("EtherNet/IP client close failed", exc_info=True)
        finally:
            super().disconnect()

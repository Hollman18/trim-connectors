from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import (
    AuthError,
    ConfigError,
    DiscoverError,
    PermanentConnectionError,
    RateLimitError,
    ReadError,
    TransientConnectionError,
)
from core.logging import log_event


class CognexVisionConnector(BaseConnector):
    connector_id = "cognex_vision"
    auth_type = "credentials"
    category = "iot"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_HTTP_PORT = 80
    DEFAULT_HTTPS_PORT = 443
    VALID_AUTH_MODES = {"auto", "none", "basic", "bearer", "api_key"}
    VALID_DEVICE_FAMILIES = {"generic", "in_sight", "dataman"}
    VALID_OPERATIONS = {"latest_result", "result", "status", "job", "request"}
    VALID_PROFILE_FIELDS = {"profile", "operation", "method", "path", "params", "headers", "json", "data", "record_path", "dry_run", "domain"}
    REDACTED_HEADER_NAMES = {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "apikey",
        "cookie",
        "set-cookie",
    }
    DEFAULT_RECORD_PATHS = [
        "results",
        "result",
        "records",
        "items",
        "data.results",
        "data.result",
        "data.records",
        "data.items",
        "payload.results",
        "payload.result",
        "jobs",
        "data.jobs",
        "status",
        "data.status",
    ]

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._preflight_summary: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            session = requests.Session()
            session.headers.update(normalized["headers"])
            session.verify = normalized["verify_tls"]
            if normalized.get("basic_auth"):
                session.auth = normalized["basic_auth"]
            if normalized.get("access_token"):
                session.headers["Authorization"] = f"Bearer {normalized['access_token']}"
            if normalized.get("api_key"):
                session.headers[normalized["api_key_header"]] = normalized["api_key"]

            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.base_delay_seconds = normalized["retry_base_delay_seconds"]
            self.retry_policy.backoff_multiplier = normalized["retry_backoff_multiplier"]
            self.retry_policy.max_delay_seconds = normalized["retry_max_delay_seconds"]

            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "preflight_url": normalized["preflight_url"],
                "health_url": normalized.get("health_url"),
                "results_url": normalized.get("results_url"),
                "jobs_url": normalized.get("jobs_url"),
                "discover_urls": list(normalized.get("discover_urls", [])),
                "verify_tls": normalized["verify_tls"],
            }
            self.config = normalized
            self._preflight_summary = {
                "mode": "dry_run" if normalized.get("dry_run") else "configured",
                "status": "not_run" if normalized.get("dry_run") else "pending",
                "preflight_url": normalized["preflight_url"],
            }
            source = self.source(
                host=normalized["base_url"],
                source_type="iot",
                vendor="cognex",
                extra={
                    "device_family": normalized["device_family"],
                    "transport": "http",
                    "auth_mode": normalized["auth_mode"],
                },
            )
            log_event(
                "info",
                "cognex_vision.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )
            self.connected = True

            if normalized.get("dry_run"):
                return True

            if normalized.get("preflight_on_connect", True):
                response = self._request_once(
                    "GET",
                    normalized["preflight_url"],
                    operation="connect_preflight",
                    allowed_statuses={200, 204},
                )
                payload = self._normalize_response(response)
                self._preflight_summary = {
                    "mode": "live",
                    "status": "ok",
                    "preflight_url": normalized["preflight_url"],
                    "status_code": response.status_code,
                    "payload_type": type(payload).__name__,
                }
                log_event(
                    "info",
                    "cognex_vision.connect.preflight_ok",
                    connector=self.connector_id,
                    status_code=response.status_code,
                    url=normalized["preflight_url"],
                )
            else:
                self._preflight_summary = {
                    "mode": "live",
                    "status": "skipped",
                    "preflight_url": normalized["preflight_url"],
                }
            return True
        except Exception as exc:
            log_event(
                "error",
                "cognex_vision.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self._preflight_summary = {}
            return False

    def disconnect(self) -> None:
        if self.client and isinstance(self.client, dict):
            session = self.client.get("session")
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        self.config = {}
        self._preflight_summary = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="iot", vendor="cognex")
        try:
            effective = self._normalize_query(query)
            request_spec = self._build_request_spec(effective, allow_unconnected=effective.get("dry_run", False))
            if effective.get("dry_run"):
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    [{
                        "operation": effective["operation"],
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    {
                        "mode": "dry_run",
                        "device_family": self.config.get("device_family"),
                        "request": self._public_request_spec(request_spec),
                        "query_trace": self._query_trace(effective, request_spec),
                        "preflight_summary": dict(self._preflight_summary or {}),
                        **({"profile": effective["profile"]} if effective.get("profile") else {}),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            response = self._request_once(
                request_spec["method"],
                request_spec["url"],
                params=request_spec.get("params"),
                headers=request_spec.get("headers"),
                json_body=request_spec.get("json"),
                data=request_spec.get("data"),
                operation=effective["operation"],
                allowed_statuses={200, 204},
            )
            payload = self._normalize_response(response)
            records = self._records_from_payload(payload, effective)
            metadata = {
                "operation": effective["operation"],
                "device_family": self.config.get("device_family"),
                "status_code": response.status_code,
                "content_type": response.headers.get("Content-Type", ""),
                "request": self._public_request_spec(request_spec),
                "record_count": len(records),
                "selected_record_path": request_spec.get("record_path"),
                "query_trace": self._query_trace(effective, request_spec),
                "preflight_summary": dict(self._preflight_summary or {}),
            }
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            if isinstance(payload, dict):
                metadata.update(self._collect_metadata(payload, exclude_paths={"results", "result", "records", "items", "jobs", "status", "data"}))
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "cognex_vision.read.failed",
                connector=self.connector_id,
                source=source,
                error=self._sanitize_for_log(error_payload),
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="iot", vendor="cognex")
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "base_url": self.config.get("base_url"),
                        "device_family": self.config.get("device_family"),
                        "auth_mode": self.config.get("auth_mode"),
                    }],
                    {
                        "mode": "dry_run",
                        "transport": "http",
                        "configured_paths": self._configured_paths_summary(),
                        "preflight_summary": dict(self._preflight_summary or {}),
                    },
                    time.time() - start,
                )
            self._ensure_connected()
            response = self._request_once("GET", self.client["preflight_url"], operation="test_preflight", allowed_statuses={200, 204})
            payload = self._normalize_response(response)
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "base_url": self.config.get("base_url"),
                    "device_family": self.config.get("device_family"),
                    "status_code": response.status_code,
                }],
                {
                    "transport": "http",
                    "auth_mode": self.config.get("auth_mode"),
                    "configured_paths": self._configured_paths_summary(),
                    "payload_type": type(payload).__name__,
                    "preflight_summary": {
                        "mode": "live",
                        "status": "ok",
                        "preflight_url": self.client["preflight_url"],
                        "status_code": response.status_code,
                    },
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="iot", vendor="cognex")
        items: List[Dict[str, Any]] = [
            {
                "type": "notes",
                "source": source,
                "product": "Cognex Vision",
                "transport": "HTTP/HTTPS",
                "relation": [
                    "This connector targets configurable northbound HTTP/HTTPS surfaces for Cognex In-Sight and DataMan style deployments.",
                    "Fieldbus channels such as EtherNet/IP, PROFINET, Modbus TCP, serial/native mode and proprietary embedded SDK routes are intentionally outside scope for this connector version.",
                    "Real firmware paths and payload shapes vary by model and version, so health/result/job endpoints remain configurable instead of hard-coded as fake universals.",
                ],
            },
            {
                "type": "configured_endpoints",
                "source": source,
                "base_url": self.config.get("base_url"),
                "device_family": self.config.get("device_family", "generic"),
                "items": self._configured_paths_summary(),
            },
        ]

        if self.config.get("dry_run"):
            items.append({
                "type": "browse_preview",
                "source": source,
                "items": [
                    {"endpoint": self.config.get("results_url") or urljoin(self.config.get("base_url", "https://cognex.local/"), "/api/results/latest"), "kind": "result", "mode": "dry_run"},
                    {"endpoint": self.config.get("health_url") or urljoin(self.config.get("base_url", "https://cognex.local/"), "/api/status"), "kind": "status", "mode": "dry_run"},
                    {"endpoint": self.config.get("jobs_url") or urljoin(self.config.get("base_url", "https://cognex.local/"), "/api/jobs"), "kind": "job", "mode": "dry_run"},
                ],
                "metadata": {"mode": "dry_run", "count": 3},
            })
            return items

        try:
            self._ensure_connected()
            preview_limit = int(self.config.get("discover_preview_limit", 10))
            success_count = 0
            error_count = 0
            for kind, url in self._discover_targets():
                try:
                    response = self._request_once("GET", url, operation=f"discover_{kind}", allowed_statuses={200, 204})
                    payload = self._normalize_response(response)
                    items.append({
                        "type": kind,
                        "source": source,
                        "url": url,
                        "status_code": response.status_code,
                        "preview": self._preview_payload(payload, limit=preview_limit),
                    })
                    success_count += 1
                except Exception as exc:
                    items.append({
                        "type": kind,
                        "source": source,
                        "url": url,
                        "error": self._error_payload(exc),
                    })
                    error_count += 1
            items.append({
                "type": "discover_summary",
                "source": source,
                "success_count": success_count,
                "error_count": error_count,
                "configured_target_count": success_count + error_count,
                "preflight_summary": dict(self._preflight_summary or {}),
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc)) from exc

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(dict(config or {}))
        auth_mode = str(resolved.get("auth_mode") or "auto").strip().lower()
        if auth_mode == "auto":
            if resolved.get("access_token"):
                auth_mode = "bearer"
            elif resolved.get("api_key"):
                auth_mode = "api_key"
            elif resolved.get("username"):
                auth_mode = "basic"
            else:
                auth_mode = "none"
        if auth_mode not in self.VALID_AUTH_MODES:
            raise ConfigError(f"Unsupported auth_mode: {auth_mode}")

        device_family = str(resolved.get("device_family") or "generic").strip().lower()
        if device_family not in self.VALID_DEVICE_FAMILIES:
            raise ConfigError(f"Unsupported device_family: {device_family}")

        base_url = self._build_base_url(resolved)
        timeout_seconds = self._coerce_int(resolved.get("timeout_seconds", self.timeout_seconds), "timeout_seconds", minimum=1)
        connect_timeout_seconds = self._coerce_float(resolved.get("connect_timeout_seconds", timeout_seconds), "connect_timeout_seconds", minimum=0.1)
        read_timeout_seconds = self._coerce_float(resolved.get("read_timeout_seconds", timeout_seconds), "read_timeout_seconds", minimum=0.1)
        max_retries = self._coerce_int(resolved.get("max_retries", self.max_retries), "max_retries", minimum=0)
        headers = self._normalize_headers(resolved.get("headers"))
        verify_tls = self._coerce_bool(resolved.get("verify_tls", True), "verify_tls")
        profiles = self._validate_profiles(resolved.get("profiles"))

        username = resolved.get("username")
        password = resolved.get("password")
        access_token = resolved.get("access_token") or resolved.get("token")
        api_key = resolved.get("api_key")
        api_key_header = str(resolved.get("api_key_header") or "X-API-Key")
        if auth_mode == "basic" and (not username or password in (None, "")):
            raise ConfigError("username and password are required when auth_mode=basic")
        if auth_mode == "bearer" and not access_token:
            raise ConfigError("access_token is required when auth_mode=bearer")
        if auth_mode == "api_key" and not api_key:
            raise ConfigError("api_key is required when auth_mode=api_key")

        preflight_path = self._normalize_path(resolved.get("preflight_path") or "/")
        health_path = self._normalize_optional_path(resolved.get("health_path"))
        results_path = self._normalize_optional_path(resolved.get("results_path"))
        jobs_path = self._normalize_optional_path(resolved.get("jobs_path"))
        discover_paths = self._coerce_str_list(resolved.get("discover_paths") or [], "discover_paths")
        discover_urls = [urljoin(base_url + "/", self._normalize_path(path).lstrip("/")) for path in discover_paths]

        return {
            "base_url": base_url,
            "host": resolved.get("host"),
            "port": self._coerce_int(resolved.get("port", self._default_port_for_base_url(base_url)), "port", minimum=1),
            "use_tls": base_url.startswith("https://"),
            "device_family": device_family,
            "auth_mode": auth_mode,
            "username": username,
            "password": password,
            "access_token": access_token,
            "api_key": api_key,
            "api_key_header": api_key_header,
            "basic_auth": (username, password) if auth_mode == "basic" else None,
            "headers": headers,
            "verify_tls": verify_tls,
            "timeout_seconds": timeout_seconds,
            "connect_timeout_seconds": connect_timeout_seconds,
            "read_timeout_seconds": read_timeout_seconds,
            "max_retries": max_retries,
            "retry_total_time_budget_seconds": self._coerce_float(resolved.get("retry_total_time_budget_seconds", timeout_seconds), "retry_total_time_budget_seconds", minimum=0.0),
            "retry_base_delay_seconds": self._coerce_float(resolved.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), "retry_base_delay_seconds", minimum=0.0),
            "retry_backoff_multiplier": self._coerce_float(resolved.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), "retry_backoff_multiplier", minimum=1.0),
            "retry_max_delay_seconds": self._coerce_float(resolved.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), "retry_max_delay_seconds", minimum=0.0),
            "dry_run": self._coerce_bool(resolved.get("dry_run", False), "dry_run"),
            "preflight_on_connect": self._coerce_bool(resolved.get("preflight_on_connect", True), "preflight_on_connect"),
            "preflight_path": preflight_path,
            "health_path": health_path,
            "results_path": results_path,
            "jobs_path": jobs_path,
            "discover_paths": discover_paths,
            "discover_preview_limit": self._coerce_int(resolved.get("discover_preview_limit", 10), "discover_preview_limit", minimum=1),
            "allow_absolute_urls": self._coerce_bool(resolved.get("allow_absolute_urls", False), "allow_absolute_urls"),
            "default_result_record_path": resolved.get("default_result_record_path") or "results",
            "default_job_record_path": resolved.get("default_job_record_path") or "jobs",
            "default_status_record_path": resolved.get("default_status_record_path") or "status",
            "profiles": profiles,
            "preflight_url": urljoin(base_url + "/", preflight_path.lstrip("/")),
            "health_url": urljoin(base_url + "/", health_path.lstrip("/")) if health_path else None,
            "results_url": urljoin(base_url + "/", results_path.lstrip("/")) if results_path else None,
            "jobs_url": urljoin(base_url + "/", jobs_path.lstrip("/")) if jobs_path else None,
            "discover_urls": discover_urls,
        }

    def _normalize_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = self._apply_profile(query)
        operation = str(effective.get("operation") or "result").strip().lower()
        if operation == "latest_result":
            operation = "result"
        if operation not in self.VALID_OPERATIONS:
            raise ConfigError(f"Unsupported operation: {operation}")
        method = str(effective.get("method") or "GET").strip().upper()
        record_path = effective.get("record_path")
        if not record_path:
            if operation == "result":
                record_path = self.config.get("default_result_record_path") or "results"
            elif operation == "job":
                record_path = self.config.get("default_job_record_path") or "jobs"
            elif operation == "status":
                record_path = self.config.get("default_status_record_path") or "status"
        normalized = dict(effective)
        normalized["profile"] = effective.get("profile")
        normalized.update({
            "operation": operation,
            "method": method,
            "record_path": record_path,
            "params": effective.get("params") if isinstance(effective.get("params"), dict) else None,
            "headers": self._normalize_headers(effective.get("headers")),
            "json": effective.get("json"),
            "data": effective.get("data"),
            "dry_run": self._coerce_bool(effective.get("dry_run", self.config.get("dry_run", False)), "dry_run"),
            "domain": effective.get("domain", "raw"),
        })
        return normalized

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        profile_name = query.get("profile")
        if not profile_name:
            return dict(query or {})
        profiles = self.config.get("profiles") or {}
        if profile_name not in profiles:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profiles[profile_name])
        merged.update(dict(query or {}))
        return merged

    def _build_request_spec(self, query: Dict[str, Any], allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        operation = query["operation"]
        if operation == "request":
            path = query.get("path")
            if not path:
                raise ConfigError("path is required when operation=request")
            if str(path).startswith("http://") or str(path).startswith("https://"):
                if not self.config.get("allow_absolute_urls", False):
                    raise ConfigError("Absolute URLs require allow_absolute_urls=true")
                url = str(path)
            else:
                url = urljoin(self.config["base_url"] + "/", self._normalize_path(path).lstrip("/"))
        elif operation == "status":
            url = self.config.get("health_url")
            if not url:
                raise ConfigError("health_path or health_url is required for operation=status")
        elif operation == "job":
            url = self.config.get("jobs_url")
            if not url:
                raise ConfigError("jobs_path or jobs_url is required for operation=job")
        else:
            url = self.config.get("results_url")
            if not url:
                raise ConfigError("results_path or results_url is required for operation=result")
        return {
            "operation": operation,
            "method": query.get("method", "GET"),
            "url": url,
            "params": query.get("params"),
            "headers": query.get("headers"),
            "json": query.get("json"),
            "data": query.get("data"),
            "record_path": query.get("record_path"),
        }

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, Any]] = None,
        json_body: Any = None,
        data: Any = None,
        operation: str = "request",
        allowed_statuses: Optional[set] = None,
    ):
        self._ensure_connected()
        session = self.client["session"]

        def _do_request():
            response = session.request(
                method,
                url,
                params=params,
                headers=headers,
                json=json_body,
                data=data,
                timeout=float(self.config.get("read_timeout_seconds", self.timeout_seconds)),
            )
            self._raise_for_status(response, operation=operation, allowed_statuses=allowed_statuses)
            return response

        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "cognex_vision.http.request",
            connector=self.connector_id,
            method=method,
            url=url,
            operation=operation,
            attempts=meta["attempts"],
            elapsed_seconds=meta["elapsed_seconds"],
            params=params,
            headers=self._sanitize_headers(headers or {}),
        )
        return response

    def _raise_for_status(self, response, *, operation: str, allowed_statuses: Optional[set] = None) -> None:
        allowed = allowed_statuses or {200}
        if response.status_code in allowed:
            return
        body_preview = (response.text or "")[:500]
        details = {
            "status_code": response.status_code,
            "url": getattr(response, "url", None),
            "operation": operation,
            "body_preview": body_preview,
        }
        if response.status_code in {401, 403}:
            raise AuthError(f"HTTP {response.status_code} calling {operation}", details=details)
        if response.status_code == 404:
            raise ReadError(f"Endpoint not found for operation {operation}", details=details)
        if response.status_code == 429:
            raise RateLimitError(f"HTTP 429 calling {operation}", details=details)
        if response.status_code >= 500:
            raise TransientConnectionError(f"HTTP {response.status_code} calling {operation}", details=details)
        raise PermanentConnectionError(f"HTTP {response.status_code} calling {operation}", details=details)

    def _normalize_response(self, response):
        content_type = (response.headers.get("Content-Type") or "").lower()
        text = response.text or ""
        if "application/json" in content_type or "+json" in content_type:
            try:
                return response.json()
            except Exception as exc:
                raise ReadError("Response declared JSON but could not be parsed", details={"url": getattr(response, "url", None)}) from exc
        if "xml" in content_type or text.lstrip().startswith("<"):
            try:
                root = ET.fromstring(text)
                return self._xml_to_data(root)
            except Exception as exc:
                raise ReadError("XML response could not be parsed", details={"url": getattr(response, "url", None)}) from exc
        if text.strip() == "":
            return {"status": "ok", "empty": True}
        try:
            return response.json()
        except Exception:
            return {"text": text}

    def _records_from_payload(self, payload: Any, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        record_path = query.get("record_path")
        selected = self._extract_by_path(payload, record_path) if record_path else None
        if selected is None:
            for candidate in self.DEFAULT_RECORD_PATHS:
                selected = self._extract_by_path(payload, candidate)
                if selected is not None:
                    break
        if selected is None:
            selected = payload

        operation = query.get("operation", "request")
        if isinstance(selected, list):
            return [self._normalize_record(item, operation=operation, index=index) for index, item in enumerate(selected, start=1)]
        if isinstance(selected, dict):
            if operation == "status" and any(k in selected for k in ("status", "health", "state")):
                return [self._normalize_record(selected, operation=operation, index=1)]
            if operation == "job" and any(k in selected for k in ("job", "jobs", "recipe", "name", "id")):
                return [self._normalize_record(selected, operation=operation, index=1)]
            if operation == "result" and any(k in selected for k in ("result", "results", "decode", "value", "score")):
                return [self._normalize_record(selected, operation=operation, index=1)]
            return [self._normalize_record({"payload": selected}, operation=operation, index=1)]
        return [self._normalize_record({"value": selected}, operation=operation, index=1)]

    def _normalize_record(self, item: Any, *, operation: str, index: int) -> Dict[str, Any]:
        if isinstance(item, dict):
            record = dict(item)
        else:
            record = {"value": item}
        record.setdefault("operation", operation)
        record.setdefault("record_index", index)
        if operation == "result":
            if "timestamp" not in record:
                record["timestamp"] = record.get("resultTime") or record.get("readTime") or record.get("time")
            if "value" not in record:
                record["value"] = record.get("result") or record.get("decode") or record.get("readString") or record.get("score")
            record.setdefault("result_value", record.get("value"))
            if "quality_score" not in record and record.get("score") is not None:
                record["quality_score"] = record.get("score")
            if "result_id" not in record:
                record["result_id"] = record.get("id") or record.get("resultId")
        elif operation == "status":
            if "status" not in record:
                record["status"] = record.get("health") or record.get("state") or record.get("text") or record.get("value")
        elif operation == "job":
            if "job_name" not in record:
                record["job_name"] = record.get("job") or record.get("name") or record.get("recipe")
        return record

    def _discover_targets(self) -> List[tuple[str, str]]:
        targets: List[tuple[str, str]] = []
        if self.config.get("health_url"):
            targets.append(("status", self.config["health_url"]))
        if self.config.get("jobs_url"):
            targets.append(("jobs", self.config["jobs_url"]))
        if self.config.get("results_url"):
            targets.append(("results", self.config["results_url"]))
        for url in self.config.get("discover_urls", []):
            targets.append(("endpoint", url))
        return targets

    def _configured_paths_summary(self) -> List[Dict[str, Any]]:
        items = [
            {"kind": "preflight", "path": self.config.get("preflight_path"), "url": self.config.get("preflight_url")},
            {"kind": "status", "path": self.config.get("health_path"), "url": self.config.get("health_url")},
            {"kind": "result", "path": self.config.get("results_path"), "url": self.config.get("results_url")},
            {"kind": "job", "path": self.config.get("jobs_path"), "url": self.config.get("jobs_url")},
        ]
        for url in self.config.get("discover_urls", []):
            items.append({"kind": "discover", "path": None, "url": url})
        return items

    def _preview_payload(self, payload: Any, *, limit: int = 10) -> Any:
        if isinstance(payload, list):
            return payload[:limit]
        if isinstance(payload, dict):
            out = {}
            for idx, (key, value) in enumerate(payload.items()):
                if idx >= limit:
                    break
                out[key] = value
            return out
        return payload

    def _xml_to_data(self, elem: ET.Element) -> Any:
        children = list(elem)
        if not children:
            text = (elem.text or "").strip()
            if elem.attrib:
                result = dict(elem.attrib)
                if text:
                    result["text"] = text
                return result
            return text
        grouped: Dict[str, List[Any]] = {}
        for child in children:
            grouped.setdefault(child.tag, []).append(self._xml_to_data(child))
        result: Dict[str, Any] = dict(elem.attrib)
        for key, values in grouped.items():
            result[key] = values[0] if len(values) == 1 else values
        text = (elem.text or "").strip()
        if text:
            result["text"] = text
        return {elem.tag: result}

    def _extract_by_path(self, payload: Any, path: Optional[str]) -> Any:
        if payload is None or not path:
            return None
        current = payload
        for raw_part in str(path).split("."):
            part = raw_part.strip()
            if part == "":
                continue
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise PermanentConnectionError("Connector is not connected")

    def _build_base_url(self, config: Dict[str, Any]) -> str:
        base_url = config.get("base_url")
        if base_url:
            value = str(base_url).strip().rstrip("/")
            if not value.startswith(("http://", "https://")):
                raise ConfigError("base_url must start with http:// or https://")
            return value
        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("base_url or host is required")
        use_tls = self._coerce_bool(config.get("use_tls", True), "use_tls")
        port = self._coerce_int(config.get("port", self.DEFAULT_HTTPS_PORT if use_tls else self.DEFAULT_HTTP_PORT), "port", minimum=1)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}".rstrip("/")

    def _default_port_for_base_url(self, base_url: str) -> int:
        return self.DEFAULT_HTTPS_PORT if str(base_url).startswith("https://") else self.DEFAULT_HTTP_PORT

    def _normalize_path(self, value: str) -> str:
        text = str(value or "").strip()
        if text == "":
            return "/"
        return text if text.startswith("/") else f"/{text}"

    def _normalize_optional_path(self, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        return self._normalize_path(str(value))

    def _normalize_headers(self, value: Any) -> Dict[str, str]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError("headers must be an object")
        return {str(k): str(v) for k, v in value.items()}

    def _sanitize_headers(self, headers: Dict[str, Any]) -> Dict[str, Any]:
        out = {}
        for key, value in (headers or {}).items():
            out[key] = "***" if str(key).lower() in self.REDACTED_HEADER_NAMES else value
        return out

    def _public_request_spec(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        public = dict(spec)
        public["headers"] = self._sanitize_headers(public.get("headers") or {})
        return public

    def _sanitize_for_log(self, payload: Any) -> Any:
        if isinstance(payload, dict):
            out = {}
            for key, value in payload.items():
                if key in {"password", "access_token", "api_key"} and value:
                    out[key] = "***"
                elif key == "headers" and isinstance(value, dict):
                    out[key] = self._sanitize_headers(value)
                else:
                    out[key] = self._sanitize_for_log(value)
            return out
        if isinstance(payload, list):
            return [self._sanitize_for_log(item) for item in payload]
        return payload

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except Exception as exc:
                raise ConfigError("profiles must be valid JSON object or dict") from exc
        if not isinstance(value, dict):
            raise ConfigError("profiles must be a dict")
        normalized: Dict[str, Dict[str, Any]] = {}
        for key, item in value.items():
            if not isinstance(item, dict):
                raise ConfigError(f"profile {key} must be an object")
            unknown_fields = sorted(set(item.keys()) - self.VALID_PROFILE_FIELDS)
            if unknown_fields:
                raise ConfigError(f"profile {key} contains unsupported fields: {', '.join(unknown_fields)}")
            normalized[str(key)] = dict(item)
        return normalized

    def _query_trace(self, query: Dict[str, Any], request_spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "operation": query.get("operation"),
            "profile": query.get("profile"),
            "domain": query.get("domain", "raw"),
            "method": request_spec.get("method"),
            "record_path": request_spec.get("record_path"),
            "params_present": bool(request_spec.get("params")),
            "headers_present": bool(request_spec.get("headers")),
            "body_mode": "json" if request_spec.get("json") is not None else "data" if request_spec.get("data") is not None else None,
            "url": request_spec.get("url"),
        }

    def _coerce_bool(self, value: Any, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, field: str, *, minimum: Optional[int] = None) -> int:
        try:
            parsed = int(value)
        except Exception as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

    def _coerce_float(self, value: Any, field: str, *, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except Exception as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

    def _coerce_str_list(self, value: Any, field: str) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item) for item in value]
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        raise ConfigError(f"{field} must be a list or comma-separated string")

    def _collect_metadata(self, payload: Dict[str, Any], exclude_paths: Optional[set] = None) -> Dict[str, Any]:
        exclude = exclude_paths or set()
        out: Dict[str, Any] = {}
        for key, value in payload.items():
            if key in exclude:
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                out[key] = value
        return out

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, PermanentConnectionError, TransientConnectionError, RateLimitError)):
            return {
                "code": exc.code,
                "message": str(exc),
                "details": getattr(exc, "details", {}),
            }
        if isinstance(exc, requests.Timeout):
            return {"code": "timeout", "message": "HTTP request timed out", "details": {}}
        if isinstance(exc, requests.ConnectionError):
            return {"code": "connection_error", "message": "HTTP connection failed", "details": {}}
        return {"code": "exception", "message": str(exc), "details": {}}

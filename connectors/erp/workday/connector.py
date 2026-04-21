from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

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
from core.retry import is_transient_exception, run_with_retry


class WorkdayConnector(BaseConnector):
    connector_id = "workday"
    auth_type = "oauth2"
    category = "erp"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_API_VERSION = "v1"
    DEFAULT_LIMIT = 100
    MAX_LIMIT = 1000
    DEFAULT_MAX_PAGES = 10
    REDACTED_HEADERS = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._auth_mode: str = "access_token"
        self._last_connect_error: Optional[Dict[str, Any]] = None

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self.config = {}
        self._last_connect_error = None
        try:
            resolved = self._resolve_nested_env_values(dict(config or {}))
            normalized = self._normalize_config(resolved)
            self.timeout_seconds = normalized["timeout_seconds"]
            self.max_retries = normalized["max_retries"]
            self.retry_policy.max_retries = self.max_retries
            self.retry_policy.total_time_budget_seconds = float(normalized.get("retry_total_time_budget_seconds", self.timeout_seconds))
            self.retry_policy.base_delay_seconds = float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds))
            self.retry_policy.backoff_multiplier = float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier))
            self.retry_policy.max_delay_seconds = float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds))

            auth_payload = self._authenticate(normalized)
            session = requests.Session()
            session.headers.update(
                {
                    "Accept": str(normalized.get("accept") or "application/json"),
                    "User-Agent": normalized["user_agent"],
                    "Authorization": f"Bearer {auth_payload['access_token']}",
                }
            )
            session.headers.update(self._coerce_mapping(normalized.get("headers"), field="headers"))
            session.verify = normalized["verify_tls"]

            self.config = normalized
            self._auth_mode = auth_payload["auth_mode"]
            self.client = {
                "session": session,
                "access_token": auth_payload["access_token"],
                "api_base_url": normalized["api_base_url"],
                "token_response": auth_payload.get("token_response", {}),
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            self.source(
                host=self.client["api_base_url"],
                source_type="erp",
                vendor="workday",
                extra={
                    "tenant": self.config.get("tenant"),
                    "api_version": self.config["api_version"],
                    "auth_mode": self._auth_mode,
                },
            )

            self.connected = True
            if not normalized.get("dry_run", False) and self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight"):
                self._preflight_connection()
            log_event(
                "info",
                "workday.connect.success",
                connector=self.connector_id,
                api_base_url=self.client["api_base_url"],
                auth_mode=self._auth_mode,
                api_version=self.config["api_version"],
                tenant=self.config.get("tenant"),
                headers=self._sanitize_headers(session.headers),
            )
            return True
        except Exception as exc:
            classified = self._classify_exception(exc)
            self._last_connect_error = self._error_payload(classified)
            log_event(
                "error",
                "workday.connect.failed",
                connector=self.connector_id,
                error=self._last_connect_error,
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        if isinstance(self.client, dict):
            session = self.client.get("session")
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        self.config = {}
        self._last_connect_error = None
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="workday")
        try:
            effective_query = self._apply_profile(self._resolve_nested_env_values(dict(query or {})))
            mode = self._resolve_read_mode(effective_query)
            if effective_query.get("dry_run", False):
                request_spec = self._build_request_spec(effective_query, mode=mode, allow_unconnected=True)
                return self.ok(
                    source,
                    "raw",
                    self._dry_run_records(effective_query, mode, request_spec),
                    {
                        "mode": "dry_run",
                        "operation": mode,
                        "request": self._preview_request(request_spec),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective_query, mode=mode)
            records, metadata = self._execute_request(mode, request_spec, effective_query)
            if effective_query.get("profile"):
                metadata["profile"] = effective_query["profile"]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            classified = self._classify_exception(exc)
            error_payload = self._error_payload(classified)
            log_event(
                "error",
                "workday.read.failed",
                connector=self.connector_id,
                error=error_payload,
                query=self._sanitize_for_log(query),
                source=source,
            )
            return self.fail(
                source,
                error_payload["message"],
                time.time() - start,
                code=error_payload["code"],
                details=error_payload["details"],
            )

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="workday")
        try:
            if not self.connected or not self.client:
                if self._last_connect_error:
                    return self.fail(
                        source,
                        self._last_connect_error["message"],
                        time.time() - start,
                        code=self._last_connect_error["code"],
                        details=self._last_connect_error["details"],
                    )
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")
            if self.config.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "mode": "dry_run",
                        "auth_mode": self._auth_mode,
                        "api_base_url": self.client["api_base_url"],
                    }],
                    {"api_version": self.config["api_version"]},
                    time.time() - start,
                )

            test_path = self._default_test_path()
            if not test_path:
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "mode": "configuration_only",
                        "auth_mode": self._auth_mode,
                        "api_base_url": self.client["api_base_url"],
                    }],
                    {
                        "note": "No concrete test_path/resource_path configured. Supply test_path or a profile/path tied to your tenant-enabled Workday API.",
                    },
                    time.time() - start,
                )

            response = self._request_json("GET", self._workday_url(test_path), operation="test", params=self._test_params())
            records = [{
                "test": "connected",
                "auth_mode": self._auth_mode,
                "api_base_url": self.client["api_base_url"],
                "api_version": self.config["api_version"],
                "path": test_path,
                "result_type": type(response).__name__,
            }]
            metadata = {"request_url": self._append_query(self._workday_url(test_path), self._test_params())}
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            classified = self._classify_exception(exc)
            error_payload = self._error_payload(classified)
            return self.fail(
                source,
                error_payload["message"],
                time.time() - start,
                code=error_payload["code"],
                details=error_payload["details"],
            )

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="erp", vendor="workday")
        items: List[dict] = []
        profiles = sorted(self._profiles().keys())
        if profiles:
            items.append({"type": "profiles", "available_profiles": profiles, "source": source})
        if not self.connected or not self.client:
            return items or [{"hint": "Connect first to inspect configured discovery paths or tenant-specific resources."}]
        if self.config.get("dry_run", False):
            items.extend([
                {
                    "type": "capabilities",
                    "source": source,
                    "supports": ["collection", "resource", "report", "custom_path"],
                    "notes": [
                        "Workday REST endpoints are tenant- and domain-specific; discovery is driven by configured discovery_paths and profiles.",
                        "SOAP remains a possible integration path in Workday, but this connector intentionally implements REST-only transport locally.",
                    ],
                },
                {
                    "type": "discovery_paths_preview",
                    "source": source,
                    "paths": self._discover_paths(),
                },
            ])
            return items
        try:
            discovery_paths = self._discover_paths()
            if not discovery_paths:
                items.append({
                    "type": "limitations",
                    "source": source,
                    "note": "Set discover_paths to actual tenant-enabled Workday REST resources to inspect them remotely.",
                })
                return items
            for path in discovery_paths[:10]:
                payload = self._request_json("GET", self._workday_url(path), operation="discover", params=self._discover_params())
                items.append(self._summarize_discovery_payload(path, payload, source))
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(self._classify_exception(exc)))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        inferred_auth_mode = normalized.get("auth_mode") or normalized.get("authentication") or normalized.get("mode")
        if not inferred_auth_mode:
            inferred_auth_mode = "access_token" if normalized.get("access_token") else "client_credentials"
        auth_mode = str(inferred_auth_mode).strip().lower()
        aliases = {
            "bearer": "access_token",
            "token": "access_token",
            "oauth2": "client_credentials" if not normalized.get("access_token") else "access_token",
            "client_credentials": "client_credentials",
            "oauth2_client_credentials": "client_credentials",
        }
        auth_mode = aliases.get(auth_mode, auth_mode)
        if auth_mode not in {"access_token", "client_credentials"}:
            raise ConfigError("auth_mode must be one of: access_token, client_credentials")

        normalized["auth_mode"] = auth_mode
        normalized["tenant"] = str(normalized.get("tenant") or normalized.get("tenant_id") or "").strip()
        normalized["host"] = self._normalize_host(normalized)
        normalized["api_version"] = self._normalize_api_version(normalized.get("api_version") or self.DEFAULT_API_VERSION)
        normalized["api_base_path"] = str(normalized.get("api_base_path") or "/ccx/api").rstrip("/")
        normalized["api_base_url"] = self._build_api_base_url(normalized)
        normalized["token_url"] = str(normalized.get("token_url") or self._build_default_token_url(normalized)).strip()
        normalized["token_audience"] = normalized.get("token_audience") or normalized.get("audience")
        normalized["scope"] = normalized.get("scope")
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1, maximum=300)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1, maximum=100)
        normalized["user_agent"] = str(normalized.get("user_agent") or "trim-workday-connector/1.0")
        normalized["connect_preflight"] = self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight")
        normalized["pagination_mode"] = str(normalized.get("pagination_mode") or "offset_limit").strip().lower()
        if normalized["pagination_mode"] not in {"offset_limit", "next", "none"}:
            raise ConfigError("pagination_mode must be one of: offset_limit, next, none")
        normalized["limit_param"] = str(normalized.get("limit_param") or "limit")
        normalized["offset_param"] = str(normalized.get("offset_param") or "offset")
        normalized["next_path"] = str(normalized.get("next_path") or "next")
        normalized["record_path"] = normalized.get("record_path")
        normalized["test_path"] = str(normalized.get("test_path") or "").strip()
        normalized["resource_path"] = str(normalized.get("resource_path") or "").strip()
        normalized["report_path"] = str(normalized.get("report_path") or "").strip()
        normalized["discover_paths"] = self._normalize_string_list(normalized.get("discover_paths"))

        if not normalized.get("dry_run", False):
            if auth_mode == "access_token":
                if not normalized.get("access_token"):
                    raise ConfigError("access_token is required for auth_mode=access_token")
            elif auth_mode == "client_credentials":
                self.require(normalized, ["client_id", "client_secret", "token_url"])
        return normalized

    def _authenticate(self, config: Dict[str, Any]) -> Dict[str, Any]:
        if config.get("dry_run", False):
            return {
                "access_token": str(config.get("access_token") or "dry-run-token"),
                "auth_mode": config["auth_mode"],
                "token_response": {"mode": "dry_run"},
            }
        if config["auth_mode"] == "access_token":
            return {
                "access_token": str(config["access_token"]),
                "auth_mode": "access_token",
                "token_response": {"source": "provided_token"},
            }
        token_data: Dict[str, Any] = {"grant_type": str(config.get("grant_type") or "client_credentials")}
        if config.get("scope") not in (None, ""):
            token_data["scope"] = config["scope"]
        if config.get("token_audience") not in (None, ""):
            token_data["audience"] = config["token_audience"]
        token_data.update(self._coerce_mapping(config.get("token_data"), field="token_data"))
        response = self._request_token(config["token_url"], token_data, verify=config["verify_tls"], client_id=str(config["client_id"]), client_secret=str(config["client_secret"]), token_headers=self._coerce_mapping(config.get("token_headers"), field="token_headers"))
        access_token = response.get("access_token")
        if not access_token:
            raise AuthError("Workday token response did not include access_token", details=self._sanitize_for_log(response))
        return {
            "access_token": str(access_token),
            "auth_mode": "client_credentials",
            "token_response": response,
        }

    def _request_token(self, token_url: str, token_data: Dict[str, Any], *, verify: bool, client_id: str, client_secret: str, token_headers: Dict[str, Any]) -> Dict[str, Any]:
        headers = {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}
        headers.update(token_headers)

        def _call():
            response = requests.post(token_url, data=token_data, headers=headers, auth=(client_id, client_secret), timeout=self.timeout_seconds, verify=verify)
            self._raise_for_status(response, operation="oauth_token")
            return response

        response, _meta = self.with_retry(_call)
        try:
            payload = response.json()
        except Exception as exc:
            raise AuthError("Workday token endpoint did not return JSON", details={"status_code": response.status_code, "url": response.url}) from exc
        if not isinstance(payload, dict):
            raise AuthError("Workday token response must be a JSON object", details={"status_code": response.status_code, "url": response.url})
        return payload

    def _preflight_connection(self) -> None:
        path = self._default_test_path()
        if not path:
            return
        payload = self._request_json("GET", self._workday_url(path), operation="connect_preflight", params=self._test_params())
        if not isinstance(payload, (list, dict)):
            raise ReadError("Workday preflight returned unexpected payload", details={"payload_type": type(payload).__name__})

    def _build_request_spec(self, query: Dict[str, Any], *, mode: str, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        if mode in {"collection", "resource", "report", "path"}:
            path = self._resolve_path(query, mode=mode)
            params = self._coerce_mapping(query.get("params"), field="params")
            if mode in {"collection", "report"}:
                limit = query.get("limit")
                if limit not in (None, ""):
                    params[self.config.get("limit_param", "limit")] = self._coerce_int(limit, field="limit", minimum=1, maximum=self.MAX_LIMIT)
                elif self.config.get("pagination_mode") != "none" and self.config.get("limit_param", "limit") not in params:
                    params[self.config.get("limit_param", "limit")] = self._coerce_int(self.config.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
                offset = query.get("offset")
                if offset not in (None, ""):
                    params[self.config.get("offset_param", "offset")] = self._coerce_int(offset, field="offset", minimum=0)
            method = str(query.get("method") or "GET").upper()
            return {
                "mode": mode,
                "method": method,
                "url": self._workday_url(path),
                "params": params,
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
                "record_path": query.get("record_path", self.config.get("record_path")),
            }
        raise ConfigError(f"Unsupported read mode: {mode}")

    def _execute_request(self, mode: str, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        return self._execute_paginated_request(request_spec, query)

    def _execute_paginated_request(self, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        pages_fetched = 0
        visited_urls: List[str] = []
        current_url = request_spec["url"]
        current_params = dict(request_spec.get("params") or {})
        max_pages = self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1, maximum=100)
        pagination_mode = str(query.get("pagination_mode") or self.config.get("pagination_mode") or "offset_limit").lower()
        next_path = str(query.get("next_path") or self.config.get("next_path") or "next")

        while current_url and pages_fetched < max_pages:
            payload = self._request_json(request_spec["method"], current_url, operation=request_spec["mode"], params=current_params, extra_headers=request_spec.get("headers"))
            pages_fetched += 1
            visited_urls.append(self._append_query(current_url, current_params))
            page_records, page_meta = self._extract_records_and_metadata(payload, request_spec.get("record_path"))
            records.extend(page_records)
            next_link = page_meta.get("next")
            if pagination_mode == "none" or request_spec["mode"] == "resource":
                current_url = None
                current_params = {}
            elif pagination_mode == "next" and next_link:
                current_url = self._workday_url(str(next_link)) if not str(next_link).startswith(("http://", "https://")) else str(next_link)
                current_params = {}
            elif pagination_mode == "offset_limit" and page_records:
                limit_param = self.config.get("limit_param", "limit")
                offset_param = self.config.get("offset_param", "offset")
                limit = int(current_params.get(limit_param, self.config.get("default_limit", self.DEFAULT_LIMIT)))
                current_offset = int(current_params.get(offset_param, 0))
                if len(page_records) < limit:
                    current_url = None
                    current_params = {}
                else:
                    current_params[offset_param] = current_offset + limit
            else:
                current_url = None
                current_params = {}

        metadata = {
            "operation": request_spec["mode"],
            "request_url": request_spec["url"],
            "pages_fetched": pages_fetched,
            "record_count": len(records),
            "visited_urls": visited_urls,
            "pagination_mode": pagination_mode,
        }
        return records, metadata

    def _request_json(self, method: str, url: str, *, operation: str, params: Optional[Dict[str, Any]] = None, extra_headers: Optional[Dict[str, Any]] = None) -> Any:
        self._ensure_connected()
        session: requests.Session = self.client["session"]

        def _call():
            headers = dict(extra_headers or {})
            response = session.request(method=method, url=url, params=params, headers=headers or None, timeout=self.timeout_seconds)
            self._raise_for_status(response, operation=operation)
            return response

        log_event(
            "info",
            "workday.request",
            connector=self.connector_id,
            operation=operation,
            method=method,
            url=url,
            params=params or {},
            headers=self._sanitize_headers({**dict(session.headers), **dict(extra_headers or {})}),
        )
        response, retry_meta = run_with_retry(
            _call,
            policy=self.retry_policy,
            retry_if=lambda exc: not isinstance(exc, RateLimitError) and is_transient_exception(exc),
        )
        try:
            payload = response.json()
        except Exception as exc:
            raise ReadError("Workday response was not valid JSON", details={"status_code": response.status_code, "url": response.url}) from exc
        log_event(
            "info",
            "workday.response",
            connector=self.connector_id,
            operation=operation,
            url=response.url,
            status_code=response.status_code,
            retry=retry_meta,
        )
        return payload

    def _raise_for_status(self, response: requests.Response, *, operation: str) -> None:
        status = int(response.status_code)
        if 200 <= status < 300:
            return
        details = {
            "operation": operation,
            "status_code": status,
            "url": getattr(response, "url", ""),
            "reason": getattr(response, "reason", ""),
            "response_preview": self._response_preview(response),
        }
        if status in {400, 401, 403}:
            raise AuthError(f"{operation} failed with HTTP {status}", details=details)
        if status == 404:
            raise ReadError(f"{operation} failed with HTTP 404", details=details)
        if status == 429:
            retry_after = None
            headers = getattr(response, "headers", {}) or {}
            if hasattr(headers, "get"):
                retry_after = headers.get("Retry-After")
            details["retry_after"] = retry_after
            raise RateLimitError(f"{operation} failed with HTTP 429", details=details)
        if status in {408, 425, 500, 502, 503, 504}:
            raise TransientConnectionError(f"{operation} failed with HTTP {status}", details=details)
        if 400 <= status < 500:
            raise PermanentConnectionError(f"{operation} failed with HTTP {status}", details=details)
        raise ReadError(f"{operation} failed with unexpected HTTP {status}", details=details)

    def _resolve_read_mode(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("mode") or query.get("operation") or "").strip().lower()
        if explicit in {"collection", "list"}:
            return "collection"
        if explicit in {"resource", "record", "item"}:
            return "resource"
        if explicit in {"report", "report_as_a_service", "raas"}:
            return "report"
        if explicit in {"path", "custom_path"}:
            return "path"
        if any(query.get(key) not in (None, "") for key in ("resource_id", "id")):
            return "resource"
        if query.get("report_path") not in (None, ""):
            return "report"
        if any(query.get(key) not in (None, "") for key in ("path", "endpoint")):
            return "path"
        return "collection"

    def _resolve_path(self, query: Dict[str, Any], *, mode: str) -> str:
        if mode == "report":
            report_path = str(query.get("report_path") or self.config.get("report_path") or "").strip()
            if not report_path:
                raise ConfigError("report_path is required for report mode")
            return report_path
        explicit_path = str(query.get("path") or query.get("endpoint") or "").strip()
        if explicit_path:
            return explicit_path
        resource_path = str(query.get("resource_path") or self.config.get("resource_path") or "").strip()
        if not resource_path:
            raise ConfigError("resource_path/path/endpoint is required")
        if mode == "resource":
            resource_id = query.get("resource_id") or query.get("id") or query.get("key")
            if resource_id in (None, ""):
                raise ConfigError("resource_id/id/key is required for resource mode")
            return f"{resource_path.rstrip('/')}/{resource_id}"
        return resource_path

    def _extract_records_and_metadata(self, payload: Any, record_path: Any) -> tuple[List[dict], Dict[str, Any]]:
        working_payload = payload
        if record_path not in (None, ""):
            try:
                working_payload = self._extract_path(payload, str(record_path))
            except KeyError:
                working_payload = []
        elif isinstance(payload, dict):
            for key in ("data", "items", "workers", "value"):
                if isinstance(payload.get(key), list):
                    working_payload = payload[key]
                    break
        records = self._records_from_payload(working_payload)
        metadata: Dict[str, Any] = {}
        if isinstance(payload, dict):
            for key in ("total", "count", "limit", "offset", "page"):
                if key in payload:
                    metadata[key] = payload[key]
            try:
                next_value = self._extract_path(payload, self.config.get("next_path") or "next")
                if next_value not in (None, ""):
                    metadata["next"] = next_value
            except KeyError:
                pass
        return records, metadata

    def _records_from_payload(self, payload: Any) -> List[dict]:
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profile = self._profiles().get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        for key, value in effective.items():
            if isinstance(merged.get(key), dict) and isinstance(value, dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
        merged["profile"] = str(profile_name)
        return merged

    def _profiles(self) -> Dict[str, Dict[str, Any]]:
        if isinstance(self.client, dict):
            return self.client.get("profiles", {})
        return self._validate_profiles(self.config.get("profiles")) if self.config else {}

    def _validate_profiles(self, profiles: Any) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, ""):
            return {}
        if isinstance(profiles, str):
            try:
                profiles = json.loads(profiles)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be an object or JSON object string") from exc
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {
            "mode", "operation", "path", "endpoint", "resource_path", "resource_id", "id", "key",
            "report_path", "params", "headers", "limit", "offset", "max_pages", "record_path",
            "pagination_mode", "next_path", "method",
        }
        validated: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            validated[str(name)] = dict(profile)
        return validated

    def _discover_paths(self) -> List[str]:
        if self.config.get("discover_paths"):
            return list(self.config["discover_paths"])
        paths = []
        if self.config.get("resource_path"):
            paths.append(self.config["resource_path"])
        if self.config.get("report_path"):
            paths.append(self.config["report_path"])
        return paths

    def _default_test_path(self) -> str:
        if self.config.get("test_path"):
            return str(self.config["test_path"])
        if self.config.get("resource_path"):
            return str(self.config["resource_path"])
        return ""

    def _test_params(self) -> Dict[str, Any]:
        params: Dict[str, Any] = {}
        if self.config.get("pagination_mode") != "none":
            params[self.config.get("limit_param", "limit")] = 1
            params[self.config.get("offset_param", "offset")] = 0
        return params

    def _discover_params(self) -> Dict[str, Any]:
        return self._test_params()

    def _summarize_discovery_payload(self, path: str, payload: Any, source: Dict[str, Any]) -> Dict[str, Any]:
        records, metadata = self._extract_records_and_metadata(payload, self.config.get("record_path"))
        preview = records[:10]
        fields: List[str] = []
        if preview and isinstance(preview[0], dict):
            fields = sorted(list(preview[0].keys()))[:50]
        return {
            "type": "resource_preview",
            "path": path,
            "record_count_preview": len(preview),
            "fields_preview": fields,
            "records_preview": preview,
            "metadata": metadata,
            "source": source,
        }

    def _ensure_connected(self) -> None:
        if not self.connected or not isinstance(self.client, dict):
            raise ConfigError("Connector is not connected")

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, RateLimitError, PermanentConnectionError, TransientConnectionError)):
            return exc
        message = str(exc).lower()
        if any(marker in message for marker in ["401", "403", "unauthorized", "forbidden", "invalid_client", "invalid_grant"]):
            return AuthError(str(exc))
        if any(marker in message for marker in ["429", "rate limit", "too many requests"]):
            return RateLimitError(str(exc))
        if any(marker in message for marker in ["timeout", "timed out", "temporarily unavailable", "503", "502", "504", "connection reset"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        return {
            "code": getattr(exc, "code", "exception"),
            "message": str(exc) or getattr(exc, "code", "exception"),
            "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {},
        }

    def _response_preview(self, response: requests.Response) -> str:
        content_type = (getattr(response, "headers", {}) or {}).get("Content-Type", "")
        text = getattr(response, "text", "") or ""
        if "json" in content_type.lower() or text.strip().startswith(("{", "[")):
            return text[:1000]
        content = getattr(response, "content", b"") or b""
        return content[:128].hex()

    def _preview_request(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "method": request_spec["method"],
            "url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            "headers": self._sanitize_headers({**dict((self.client or {}).get("session", {}).headers if isinstance(self.client, dict) and hasattr(self.client.get("session"), "headers") else {}), **dict(request_spec.get("headers") or {})}),
        }

    def _append_query(self, url: str, params: Dict[str, Any]) -> str:
        parsed = urlparse(url)
        merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in (params or {}).items():
            if value is not None:
                merged[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))

    def _sanitize_headers(self, headers: Any) -> Dict[str, Any]:
        sanitized: Dict[str, Any] = {}
        for key, value in dict(headers or {}).items():
            lowered = str(key).lower()
            if lowered in self.REDACTED_HEADERS or any(marker in lowered for marker in ("token", "secret", "password", "authorization", "cookie", "key")):
                sanitized[str(key)] = "***"
            else:
                sanitized[str(key)] = value
        return sanitized

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            return {str(k): self._sanitize_for_log(v, key_name=str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(item, key_name=key_name) for item in value]
        if any(marker in lowered for marker in ("token", "secret", "password", "authorization", "cookie", "key")):
            return "***" if value not in (None, "") else value
        return value

    def _resolve_nested_env_values(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_nested_env_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_nested_env_values(v) for v in value]
        return AuthManager.resolve_env(value)

    def _normalize_api_version(self, value: Any) -> str:
        version = str(value or self.DEFAULT_API_VERSION).strip().lower().lstrip("/")
        if not version:
            raise ConfigError("api_version cannot be empty")
        return version

    def _normalize_host(self, config: Dict[str, Any]) -> str:
        host = str(config.get("host") or config.get("base_url") or config.get("workday_host") or "").strip().rstrip("/")
        if not host:
            raise ConfigError("host/base_url/workday_host is required")
        if not host.startswith(("https://", "http://")):
            host = f"https://{host}"
        return host.rstrip("/")

    def _build_api_base_url(self, config: Dict[str, Any]) -> str:
        explicit = str(config.get("api_base_url") or "").strip().rstrip("/")
        if explicit:
            if not explicit.startswith(("https://", "http://")):
                raise ConfigError("api_base_url must start with https:// or http://")
            return explicit
        tenant = str(config.get("tenant") or "").strip()
        if not tenant:
            raise ConfigError("tenant is required unless api_base_url is provided explicitly")
        return f"{config['host'].rstrip('/')}{str(config.get('api_base_path') or '/ccx/api').rstrip('/')}/{str(config.get('api_version') or self.DEFAULT_API_VERSION).strip('/')}/{tenant}"

    def _build_default_token_url(self, config: Dict[str, Any]) -> str:
        explicit = str(config.get("token_url") or "").strip()
        if explicit:
            return explicit
        tenant = str(config.get("tenant") or "").strip()
        if not tenant:
            return ""
        return f"{config['host'].rstrip('/')}/ccx/oauth2/{tenant}/token"

    def _workday_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        self._ensure_connected()
        if path.startswith("/"):
            return urljoin(f"{self.config['host'].rstrip('/')}/", path.lstrip("/"))
        return urljoin(f"{self.client['api_base_url'].rstrip('/')}/", path.lstrip("/"))

    def _normalize_string_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
            return [item.strip() for item in value.split(",") if item.strip()]
        raise ConfigError("Expected a string list or JSON array string")

    def _coerce_mapping(self, value: Any, *, field: str) -> Dict[str, Any]:
        if value in (None, ""):
            return {}
        if isinstance(value, dict):
            return dict(value)
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError(f"{field} must be a mapping or JSON object string") from exc
            if not isinstance(parsed, dict):
                raise ConfigError(f"{field} must be a mapping")
            return parsed
        raise ConfigError(f"{field} must be a mapping")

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

    def _extract_path(self, payload: Any, path: str) -> Any:
        current = payload
        normalized = str(path).replace("[", ".").replace("]", "")
        for raw_part in normalized.split("."):
            part = raw_part.strip()
            if not part:
                continue
            if isinstance(current, list):
                try:
                    current = current[int(part)]
                    continue
                except (ValueError, IndexError) as exc:
                    raise KeyError(path) from exc
            if isinstance(current, dict) and part in current:
                current = current[part]
                continue
            raise KeyError(path)
        return current

    def _dry_run_records(self, query: Dict[str, Any], mode: str, request_spec: Dict[str, Any]) -> List[dict]:
        if mode == "resource":
            resource_id = query.get("resource_id") or query.get("id") or "demo-id"
            return [{"id": resource_id, "descriptor": f"Demo {resource_id}", "_preview": {"mode": mode}}]
        if mode == "report":
            return [{"report_row": 1, "_preview": {"path": request_spec["url"]}}]
        return [{"id": "demo-1", "descriptor": "Demo Worker", "_preview": {"mode": mode, "url": request_spec["url"]}}]

from __future__ import annotations

import base64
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


class AvevaMesConnector(BaseConnector):
    """AVEVA MES connector over a northbound HTTP OData/REST surface.

    This implementation is intentionally scoped to the most locally defensible
    integration path for this repo: an AVEVA MES deployment that exposes a
    northbound HTTP(S) surface suitable for service-document inspection,
    metadata discovery, entity-set style reads, or adjacent REST requests.

    Explicitly out of scope:
    - Windows-only proprietary client SDKs and thick-client automation.
    - Direct database-schema coupling as the primary connector surface.
    - SOAP/WCF claims without a validated target surface.
    - Write/update/delete semantics.
    """

    connector_id = "aveva_mes"
    auth_type = "credentials"
    category = "mes"
    timeout_seconds = 30
    max_retries = 3

    DEFAULT_PORT = 443
    DEFAULT_ODATA_BASE_PATH = "/api/odata"
    DEFAULT_SERVICE_ROOT = ""
    DEFAULT_LIMIT = 100
    DEFAULT_MAX_LIMIT = 10000
    DEFAULT_MAX_PAGES = 10
    DEFAULT_DISCOVER_ROOTS = ["", "MES", "Production", "Operations"]
    VALID_AUTH_MODES = {"auto", "basic", "bearer", "pat", "api_key_header", "session", "none"}
    VALID_OPERATIONS = {"service_document", "metadata", "entity_set", "request"}
    REDACTED_KEYS = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "apikey",
        "x-auth-token",
        "x-session-id",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.auth_mode = "none"
        self._driver_name = "requests"

    def connect(self, config: dict) -> bool:
        try:
            resolved = self._resolve_nested_env_values(dict(config or {}))
            normalized = self._normalize_config(resolved)

            session = requests.Session()
            session.verify = normalized["verify_tls"]
            session.headers.update(
                {
                    "Accept": str(normalized.get("accept") or "application/json, application/xml;q=0.9, text/plain;q=0.8, */*;q=0.7"),
                    "User-Agent": str(normalized.get("user_agent") or "trim-connectors-aveva-mes/1.0"),
                }
            )
            session.headers.update(self._coerce_mapping(normalized.get("headers"), field="headers"))

            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = self._coerce_float(
                normalized.get("retry_total_time_budget_seconds", self.timeout_seconds),
                field="retry_total_time_budget_seconds",
                minimum=0.0,
            )
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.base_delay_seconds = self._coerce_float(
                normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds),
                field="retry_base_delay_seconds",
                minimum=0.0,
            )
            self.retry_policy.backoff_multiplier = self._coerce_float(
                normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier),
                field="retry_backoff_multiplier",
                minimum=1.0,
            )
            self.retry_policy.max_delay_seconds = self._coerce_float(
                normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds),
                field="retry_max_delay_seconds",
                minimum=0.0,
            )

            auth = self._build_auth(normalized)
            if auth.get("authorization_header"):
                session.headers["Authorization"] = str(auth["authorization_header"])
            if auth.get("basic_auth"):
                session.auth = auth["basic_auth"]
            for cookie_name, cookie_value in auth.get("cookies", {}).items():
                session.cookies.set(str(cookie_name), str(cookie_value))
            for header_name, header_value in auth.get("extra_headers", {}).items():
                session.headers[str(header_name)] = str(header_value)

            self.config = normalized
            self.auth_mode = auth["mode"]
            self.client = {
                "base_url": normalized["base_url"],
                "session": session,
                "auth": auth,
                "default_params": self._coerce_mapping(normalized.get("default_params"), field="default_params"),
                "profiles": self._validate_profiles(normalized.get("profiles")),
                "discover_roots": self._discover_roots_from_config(normalized),
            }
            self.source(
                host=normalized["base_url"],
                source_type="mes",
                vendor="aveva",
                extra={
                    "product_family": normalized.get("product_family"),
                    "surface": normalized.get("surface"),
                    "auth_mode": auth["mode"],
                    "odata_base_path": normalized.get("odata_base_path"),
                    "service_root": normalized.get("service_root"),
                },
            )
            log_event(
                "info",
                "aveva_mes.connect.success",
                connector=self.connector_id,
                base_url=normalized["base_url"],
                product_family=normalized.get("product_family"),
                surface=normalized.get("surface"),
                auth_mode=auth["mode"],
                driver=self._driver_name,
                verify_tls=session.verify,
                headers=self._sanitize_headers(session.headers),
            )
            self.connected = True
            if normalized.get("preflight_on_connect") and not normalized.get("dry_run"):
                self._run_connect_preflight(normalized)
            return True
        except Exception as exc:
            log_event(
                "error",
                "aveva_mes.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(self._resolve_nested_env_values(dict(config or {}))),
            )
            self.connected = False
            self.config = {}
            self.client = None
            self.auth_mode = "none"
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
        self.auth_mode = "none"
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="mes", vendor="aveva")
        try:
            effective_query = self._apply_profile(self._resolve_nested_env_values(dict(query or {})))
            if effective_query.get("dry_run", False):
                request_spec = self._build_request_spec(effective_query, allow_unconnected=True)
                return self.ok(
                    source,
                    "raw",
                    [{
                        "mode": request_spec["mode"],
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    {"mode": "dry_run", "request": self._preview_request_spec(request_spec)},
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective_query)
            records, metadata = self._execute_request(request_spec)
            if effective_query.get("profile"):
                metadata["profile"] = effective_query["profile"]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "aveva_mes.read.failed",
                connector=self.connector_id,
                error=self._sanitize_for_log(error_payload),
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
        source = self._last_source or self.source(source_type="mes", vendor="aveva")
        try:
            self._ensure_connected()
            if self._coerce_bool(self.config.get("dry_run", False), field="dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "mode": "dry_run",
                        "auth_mode": self.auth_mode,
                        "surface": self.config.get("surface"),
                        "product_family": self.config.get("product_family"),
                        "service_document_path": self._service_document_path(self._resolve_root({})),
                    }],
                    {"mode": "dry_run", "service": "aveva_mes_odata_rest"},
                    time.time() - start,
                )
            root = self._resolve_root({})
            request_spec = self._build_request_spec({
                "operation": self.config.get("healthcheck_operation", "service_document"),
                "root": root,
                "response_mode": self.config.get("healthcheck_response_mode", "json"),
            })
            response = self._request_once(request_spec)
            payload = self._normalize_response(response, request_spec)
            service_names = self._service_document_names(payload.get("raw_body")) if request_spec["mode"] == "service_document" else []
            record = {
                "test": "connected",
                "auth_mode": self.auth_mode,
                "surface": self.config.get("surface"),
                "product_family": self.config.get("product_family"),
                "status_code": response.status_code,
                "path": self._path_for_mode(request_spec["mode"], root=root),
                "content_type": payload["content_type"],
            }
            if service_names:
                record["service_count_preview"] = len(service_names)
                record["services_preview"] = service_names[:10]
            return self.ok(source, "raw", [record], payload["metadata"], time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(
                source,
                error_payload["message"],
                time.time() - start,
                code=error_payload["code"],
                details=error_payload["details"],
            )

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="mes", vendor="aveva")
        try:
            items: List[dict] = [{
                "type": "capabilities",
                "source": source,
                "supported_operations": sorted(self.VALID_OPERATIONS),
                "auth_modes": sorted(self.VALID_AUTH_MODES),
                "product_family": self.config.get("product_family") if self.config else "aveva_mes_odata_like",
                "surface": self.config.get("surface") if self.config else "odata_rest",
                "discovered_roots": self._discover_roots_from_config(self.config) if self.config else list(self.DEFAULT_DISCOVER_ROOTS),
                "notes": [
                    "This implementation targets AVEVA MES deployments that expose a northbound HTTP(S) OData/REST surface.",
                    "It is intentionally scoped to service-document inspection, metadata discovery, entity-set style reads and generic HTTP request mode on the same surface.",
                    "Direct proprietary SDK automation, undocumented DB coupling, SOAP/WCF claims and write semantics remain out of scope for this connector.",
                ],
            }]
            profiles = sorted(self._profiles().keys())
            if profiles:
                items.append({
                    "type": "profiles",
                    "available_profiles": profiles,
                    "source": source,
                })
            if self.config:
                items.append({
                    "type": "configuration",
                    "source": source,
                    "odata_base_path": self.config.get("odata_base_path"),
                    "service_root": self.config.get("service_root"),
                    "preflight_on_connect": self.config.get("preflight_on_connect"),
                    "preflight_operation": self.config.get("preflight_operation"),
                })
            if not self.connected or not self.client:
                return items

            for root in self.client.get("discover_roots", [])[: int(self.config.get("discover_root_limit", 4))]:
                try:
                    service_spec = self._build_request_spec({
                        "operation": "service_document",
                        "root": root,
                        "response_mode": "json",
                    })
                    service_response = self._request_once(service_spec)
                    service_payload = self._normalize_response(service_response, service_spec)
                    items.append(self._discover_service_document_item(root, service_response, service_payload, source))
                    if self._coerce_bool(self.config.get("discover_include_metadata", True), field="discover_include_metadata"):
                        metadata_spec = self._build_request_spec({
                            "operation": "metadata",
                            "root": root,
                            "response_mode": "text",
                        })
                        metadata_response = self._request_once(metadata_spec)
                        metadata_payload = self._normalize_response(metadata_response, metadata_spec)
                        items.append(self._discover_metadata_item(root, metadata_response, metadata_payload, source))
                except Exception as exc:
                    items.append(self._discover_error_item(root, exc, source))
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        normalized["base_url"] = self._build_base_url(normalized)
        normalized["odata_base_path"] = self._normalize_path(normalized.get("odata_base_path") or self.DEFAULT_ODATA_BASE_PATH)
        normalized["service_root"] = self._normalize_root(normalized.get("service_root", self.DEFAULT_SERVICE_ROOT))
        auth_mode = str(normalized.get("auth_mode") or normalized.get("authentication") or "auto").strip().lower()
        auth_mode_aliases = {
            "token": "bearer",
            "access_token": "bearer",
            "apikey": "api_key_header",
            "api_key": "api_key_header",
            "cookie": "session",
            "personal_access_token": "pat",
        }
        auth_mode = auth_mode_aliases.get(auth_mode, auth_mode)
        if auth_mode not in self.VALID_AUTH_MODES:
            raise ConfigError("auth_mode must be one of: auto, basic, bearer, pat, api_key_header, session, none")
        normalized["auth_mode"] = self._resolve_auth_mode(auth_mode, normalized)
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.DEFAULT_MAX_LIMIT)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1)
        normalized["discover_root_limit"] = self._coerce_int(normalized.get("discover_root_limit", len(self.DEFAULT_DISCOVER_ROOTS)), field="discover_root_limit", minimum=1)
        normalized["discover_include_metadata"] = self._coerce_bool(normalized.get("discover_include_metadata", True), field="discover_include_metadata")
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.001)
        normalized["preflight_on_connect"] = self._coerce_bool(normalized.get("preflight_on_connect", True), field="preflight_on_connect")
        normalized["preflight_operation"] = str(normalized.get("preflight_operation") or "service_document").strip().lower()
        if normalized["preflight_operation"] not in {"service_document", "metadata", "request"}:
            raise ConfigError("preflight_operation must be one of: service_document, metadata, request")
        normalized["preflight_response_mode"] = str(normalized.get("preflight_response_mode") or ("text" if normalized["preflight_operation"] == "metadata" else "json")).strip().lower()
        normalized["surface"] = str(normalized.get("surface") or "odata_rest").strip().lower()
        normalized["product_family"] = str(normalized.get("product_family") or "aveva_mes_odata_like").strip().lower()
        return normalized

    def _build_auth(self, config: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(config["auth_mode"])
        if mode == "none":
            return {"mode": "none"}
        if mode == "basic":
            username = config.get("username") or config.get("user")
            password = config.get("password") or config.get("passwd")
            if username in (None, "") or password in (None, ""):
                raise AuthError("username/user and password/passwd are required for auth_mode=basic")
            return {
                "mode": "basic",
                "basic_auth": (str(username), str(password)),
            }
        if mode == "pat":
            username = str(config.get("username") or "")
            token = config.get("pat_token") or config.get("personal_access_token") or config.get("access_token") or config.get("token")
            if token in (None, ""):
                raise AuthError("pat_token/personal_access_token/access_token/token is required for auth_mode=pat")
            basic = base64.b64encode(f"{username}:{token}".encode("utf-8")).decode("ascii")
            return {
                "mode": "pat",
                "authorization_header": f"Basic {basic}",
            }
        if mode == "bearer":
            access_token = config.get("access_token") or config.get("token")
            if not access_token:
                raise AuthError("access_token/token is required for auth_mode=bearer")
            return {
                "mode": "bearer",
                "authorization_header": f"Bearer {str(access_token)}",
            }
        if mode == "api_key_header":
            header_name = str(config.get("api_key_header") or config.get("header_name") or "X-API-Key")
            api_key = config.get("api_key") or config.get("api_token")
            if api_key in (None, ""):
                raise AuthError("api_key/api_token is required for auth_mode=api_key_header")
            return {
                "mode": "api_key_header",
                "extra_headers": {header_name: str(api_key)},
            }
        if mode == "session":
            cookie_name = str(config.get("session_cookie_name") or "JSESSIONID")
            session_id = config.get("session_id") or config.get("session_cookie") or config.get(cookie_name)
            if session_id in (None, ""):
                raise AuthError("session_id/session_cookie is required for auth_mode=session")
            cookies = {cookie_name: str(session_id)}
            route_cookie_name = config.get("route_cookie_name")
            route_cookie_value = config.get("route_cookie_value")
            if route_cookie_name not in (None, "") and route_cookie_value not in (None, ""):
                cookies[str(route_cookie_name)] = str(route_cookie_value)
            return {
                "mode": "session",
                "cookies": cookies,
            }
        raise AuthError(f"Unsupported auth mode: {mode}")

    def _build_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        operation = self._resolve_operation(query)
        if operation == "request":
            return self._build_generic_request_spec(query)
        if operation == "metadata":
            return self._build_metadata_request_spec(query)
        if operation == "service_document":
            return self._build_service_document_request_spec(query)
        return self._build_entity_request_spec(query)

    def _build_service_document_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        root = self._resolve_root(query)
        headers = self._merged_headers(query)
        params = self._merged_params(query)
        return {
            "mode": "service_document",
            "operation": "service_document",
            "root": root,
            "resource_path": self._service_document_path(root),
            "method": "GET",
            "url": self._build_url(self._service_document_path(root)),
            "params": params,
            "headers": headers,
            "json": None,
            "data": None,
            "timeout": self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001),
            "response_mode": str(query.get("response_mode", "json")).lower(),
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 50000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": 1,
        }

    def _build_metadata_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        root = self._resolve_root(query)
        headers = self._merged_headers(query)
        headers.setdefault("Accept", "application/xml, text/xml;q=0.9, application/json;q=0.8, */*;q=0.7")
        params = self._merged_params(query)
        return {
            "mode": "metadata",
            "operation": "metadata",
            "root": root,
            "resource_path": self._metadata_path(root),
            "method": "GET",
            "url": self._build_url(self._metadata_path(root)),
            "params": params,
            "headers": headers,
            "json": None,
            "data": None,
            "timeout": self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001),
            "response_mode": str(query.get("response_mode", "text")).lower(),
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 50000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": 1,
        }

    def _build_entity_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        root = self._resolve_root(query)
        entity_set = query.get("entity_set") or query.get("dataset") or query.get("resource")
        if not entity_set:
            raise ConfigError("entity_set/dataset/resource is required for entity_set reads")
        headers = self._merged_headers(query)
        params = self._merged_params(query)
        self._merge_odata_query_options(params, query)
        if query.get("limit") not in (None, "") and "$top" not in params:
            params["$top"] = self._coerce_int(query.get("limit"), field="limit", minimum=1, maximum=self.DEFAULT_MAX_LIMIT)
        elif "$top" not in params:
            params["$top"] = self._coerce_int(self.config.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.DEFAULT_MAX_LIMIT)
        if query.get("offset") not in (None, "") and "$skip" not in params:
            params["$skip"] = self._coerce_int(query.get("offset"), field="offset", minimum=0)
        response_mode = str(query.get("response_mode", self.config.get("response_mode", "json"))).lower()
        if response_mode not in {"json", "text", "binary", "auto"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")
        return {
            "mode": "entity_set",
            "operation": "entity_set",
            "root": root,
            "entity_set": str(entity_set),
            "resource_path": self._entity_set_path(root, str(entity_set)),
            "method": str(query.get("method") or "GET").upper(),
            "url": self._build_url(self._entity_set_path(root, str(entity_set))),
            "params": params,
            "headers": headers,
            "json": query.get("json"),
            "data": query.get("body") or query.get("data"),
            "timeout": self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001),
            "response_mode": response_mode,
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 50000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1),
        }

    def _build_generic_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        path = str(query.get("path") or query.get("endpoint") or "").strip()
        if not path:
            raise ConfigError("path/endpoint is required for operation=request")
        headers = self._merged_headers(query)
        params = self._merged_params(query)
        response_mode = str(query.get("response_mode", "auto")).lower()
        if response_mode not in {"json", "text", "binary", "auto"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")
        return {
            "mode": "request",
            "operation": "request",
            "resource_path": path,
            "method": str(query.get("method") or ("GET" if query.get("body") in (None, "") else "POST")).upper(),
            "url": self._build_url(path) if not path.startswith(("http://", "https://")) else path,
            "params": params,
            "headers": headers,
            "json": query.get("json"),
            "data": query.get("body") or query.get("data"),
            "timeout": self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001),
            "response_mode": response_mode,
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 50000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": self._coerce_int(query.get("max_pages", 1), field="max_pages", minimum=1),
        }

    def _execute_request(self, request_spec: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        page_summaries: List[dict] = []
        pages_fetched = 0
        next_request: Optional[Dict[str, Any]] = dict(request_spec)
        max_pages = int(request_spec.get("max_pages", 1))

        while next_request and pages_fetched < max_pages:
            response = self._request_once(next_request)
            payload = self._normalize_response(response, next_request)
            pages_fetched += 1
            records.extend(payload["records"])
            page_summaries.append(
                {
                    "page": pages_fetched,
                    "status_code": response.status_code,
                    "record_count": len(payload["records"]),
                    "url": response.url,
                }
            )
            next_request = self._next_request(next_request, payload)

        metadata = {
            "mode": request_spec["mode"],
            "operation": request_spec.get("operation", request_spec["mode"]),
            "method": request_spec["method"],
            "url": request_spec["url"],
            "resource_path": request_spec.get("resource_path"),
            "root": request_spec.get("root"),
            "entity_set": request_spec.get("entity_set"),
            "pages_fetched": pages_fetched,
            "page_summaries": page_summaries,
        }
        if page_summaries:
            metadata["status_code"] = page_summaries[-1]["status_code"]
        if next_request is not None:
            metadata["truncated"] = True
            metadata["truncation_reason"] = "max_pages_reached"
        return records, metadata

    def _next_request(self, current_request: Dict[str, Any], payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        metadata = payload.get("metadata", {})
        if not metadata.get("has_more"):
            return None
        next_link = metadata.get("next_link")
        if next_link:
            next_request = dict(current_request)
            next_request["url"] = self._build_url(str(next_link)) if not str(next_link).startswith(("http://", "https://")) else str(next_link)
            next_request["params"] = None
            return next_request
        params = dict(current_request.get("params") or {})
        top = int(params.get("$top") or self.DEFAULT_LIMIT)
        skip = int(params.get("$skip") or 0)
        next_request = dict(current_request)
        params["$skip"] = skip + top
        next_request["params"] = params
        return next_request

    def _request_once(self, request_spec: Dict[str, Any]) -> requests.Response:
        session: requests.Session = self.client["session"]
        method = request_spec["method"]
        url = self._append_query(request_spec["url"], request_spec.get("params") or {})

        def _do_request():
            response = session.request(
                method,
                url,
                headers=request_spec.get("headers"),
                data=request_spec.get("data"),
                json=request_spec.get("json"),
                timeout=request_spec["timeout"],
            )
            self._raise_for_status(response, method, url, context=str(request_spec.get("mode") or "request"))
            return response

        log_event(
            "info",
            "aveva_mes.request",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=url,
            headers=self._sanitize_headers(request_spec.get("headers") or {}),
        )
        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "aveva_mes.response",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=response.url,
            status_code=response.status_code,
            elapsed_seconds=meta["elapsed_seconds"],
            attempts=meta["attempts"],
        )
        return response

    def _raise_for_status(self, response: requests.Response, method: str, url: str, *, context: str) -> None:
        status = response.status_code
        if 200 <= status < 400:
            return
        details = {
            "context": context,
            "method": method,
            "url": url,
            "status_code": status,
            "reason": response.reason,
            "response_headers": dict(response.headers),
            "response_preview": self._response_preview(response),
        }
        if status in {401, 403}:
            raise AuthError(f"HTTP {status} authentication/authorization error", details=details)
        if status == 404:
            raise ReadError("HTTP 404 resource not found", details=details)
        if status == 409:
            raise PermanentConnectionError("HTTP 409 conflict", details=details)
        if status == 422:
            raise PermanentConnectionError("HTTP 422 validation error", details=details)
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after is not None:
                details["retry_after"] = retry_after
            raise RateLimitError("HTTP 429 rate limit exceeded", details=details)
        if status in {408, 425, 502, 503, 504} or 500 <= status <= 599:
            raise TransientConnectionError(f"HTTP {status} transient server error", details=details)
        if 400 <= status <= 499:
            raise PermanentConnectionError(f"HTTP {status} client error", details=details)
        raise ReadError(f"Unexpected HTTP status {status}", details=details)

    def _normalize_response(self, response: requests.Response, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        response_mode = request_spec.get("response_mode", "json")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        metadata: Dict[str, Any] = {
            "content_type": content_type or None,
            "status_code": response.status_code,
            "url": response.url,
        }
        if request_spec.get("include_response_headers"):
            metadata["response_headers"] = dict(response.headers)

        if response_mode == "text":
            text = response.text
            truncated = len(text) > request_spec["text_truncate_at"]
            if truncated:
                text = text[: request_spec["text_truncate_at"]]
            return {
                "records": [{"type": "text", "content": text, "truncated": truncated, "content_type": content_type or "text/plain"}],
                "metadata": metadata,
                "content_type": content_type,
                "raw_body": text,
            }
        if response_mode == "binary":
            raw = response.content or b""
            return {
                "records": [{
                    "type": "binary",
                    "encoding": "base64",
                    "content": base64.b64encode(raw).decode("ascii"),
                    "size_bytes": len(raw),
                    "preview_hex": raw[: request_spec["binary_preview_bytes"]].hex(),
                    "content_type": content_type or "application/octet-stream",
                }],
                "metadata": metadata,
                "content_type": content_type,
                "raw_body": raw,
            }
        if response_mode == "auto" and not self._looks_like_json(content_type, response.text):
            return self._normalize_response(response, {**request_spec, "response_mode": "text"})
        try:
            body = response.json()
        except Exception:
            if response_mode == "json":
                raise ReadError("Response was expected to be JSON but could not be parsed", details={"url": response.url, "content_type": content_type})
            return self._normalize_response(response, {**request_spec, "response_mode": "text"})
        records = self._extract_records(body, request_spec.get("record_path"))
        metadata.update(self._extract_metadata(body))
        return {"records": records, "metadata": metadata, "content_type": content_type, "raw_body": body}

    def _extract_records(self, body: Any, record_path: Optional[str]) -> List[dict]:
        payload = body
        if record_path:
            payload = self._extract_path(body, str(record_path))
        elif isinstance(body, dict):
            if isinstance(body.get("value"), list):
                payload = body["value"]
            elif isinstance(body.get("value"), dict):
                payload = [body["value"]]
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _extract_metadata(self, body: Any) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(body, dict):
            for key in ["@odata.context", "@odata.count", "@odata.nextLink", "@odata.deltaLink"]:
                if key in body:
                    metadata[self._odata_meta_key_to_snake(key)] = body[key]
            if "@odata.nextLink" in body:
                metadata["has_more"] = True
                metadata["next_link"] = body.get("@odata.nextLink")
            elif isinstance(body.get("value"), list):
                metadata["has_more"] = False
        return metadata

    def _discover_service_document_item(self, root: str, response: requests.Response, payload: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
        services = self._service_document_names(payload.get("raw_body"))
        return {
            "type": "service_document",
            "root": root,
            "path": self._service_document_path(root),
            "status_code": response.status_code,
            "service_count_preview": len(services),
            "services_preview": services[:25],
            "source": source,
        }

    def _discover_metadata_item(self, root: str, response: requests.Response, payload: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
        text_record = payload["records"][0] if payload.get("records") else {}
        text = text_record.get("content") if isinstance(text_record, dict) else ""
        entity_names = self._metadata_entity_names(text)
        return {
            "type": "metadata",
            "root": root,
            "path": self._metadata_path(root),
            "status_code": response.status_code,
            "entity_count_preview": len(entity_names),
            "entities_preview": entity_names[:50],
            "source": source,
        }

    def _discover_error_item(self, root: str, exc: Exception, source: Dict[str, Any]) -> Dict[str, Any]:
        error_payload = self._error_payload(exc)
        return {
            "type": "root_error",
            "root": root,
            "source": source,
            "error": error_payload,
        }

    def _run_connect_preflight(self, config: Dict[str, Any]) -> None:
        request_spec = self._build_preflight_request_spec(config)
        response = self._request_once(request_spec)
        self._normalize_response(response, request_spec)

    def _build_preflight_request_spec(self, config: Dict[str, Any]) -> Dict[str, Any]:
        operation = str(config.get("preflight_operation") or "service_document")
        if operation == "request":
            path = config.get("preflight_path") or self._service_document_path(config.get("service_root", self.DEFAULT_SERVICE_ROOT))
            return self._build_request_spec({
                "operation": "request",
                "path": path,
                "method": config.get("preflight_method", "GET"),
                "response_mode": config.get("preflight_response_mode", "json"),
                "timeout_seconds": config.get("connect_timeout_seconds", config.get("timeout_seconds", self.timeout_seconds)),
            })
        return self._build_request_spec({
            "operation": operation,
            "root": config.get("preflight_root", config.get("service_root", self.DEFAULT_SERVICE_ROOT)),
            "response_mode": config.get("preflight_response_mode", "text" if operation == "metadata" else "json"),
            "timeout_seconds": config.get("connect_timeout_seconds", config.get("timeout_seconds", self.timeout_seconds)),
        })

    def _resolve_operation(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("operation") or query.get("mode") or "").strip().lower()
        if explicit:
            if explicit not in self.VALID_OPERATIONS:
                raise ConfigError(f"operation must be one of: {', '.join(sorted(self.VALID_OPERATIONS))}")
            return explicit
        if any(query.get(key) not in (None, "") for key in ("entity_set", "dataset", "resource")):
            return "entity_set"
        return "service_document"

    def _resolve_root(self, query: Dict[str, Any]) -> str:
        return self._normalize_root(query.get("root", self.config.get("service_root", self.DEFAULT_SERVICE_ROOT)))

    def _merged_headers(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base_headers = dict(self.client["session"].headers) if isinstance(self.client, dict) else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))
        return headers

    def _merged_params(self, query: Dict[str, Any]) -> Dict[str, Any]:
        params = dict(self.client.get("default_params", {})) if isinstance(self.client, dict) else {}
        params.update(self._coerce_mapping(query.get("params"), field="query.params"))
        return params

    def _merge_odata_query_options(self, params: Dict[str, Any], query: Dict[str, Any]) -> None:
        option_map = {
            "select": "$select",
            "$select": "$select",
            "filter": "$filter",
            "$filter": "$filter",
            "orderby": "$orderby",
            "$orderby": "$orderby",
            "count": "$count",
            "$count": "$count",
            "apply": "$apply",
            "$apply": "$apply",
            "search": "$search",
            "$search": "$search",
            "expand": "$expand",
            "$expand": "$expand",
        }
        for input_key, param_key in option_map.items():
            if query.get(input_key) not in (None, ""):
                value = query[input_key]
                if param_key == "$count" and not isinstance(value, str):
                    value = "true" if self._coerce_bool(value, field=input_key) else "false"
                params[param_key] = value

    def _profiles(self) -> Dict[str, Dict[str, Any]]:
        if isinstance(self.client, dict):
            return self.client.get("profiles", {})
        return self._validate_profiles(self.config.get("profiles")) if self.config else {}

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

    def _validate_profiles(self, profiles: Any) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, ""):
            return {}
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {
            "operation", "mode", "root", "entity_set", "dataset", "resource", "path", "endpoint",
            "method", "params", "headers", "record_path", "response_mode", "timeout_seconds", "limit", "offset",
            "select", "filter", "orderby", "count", "apply", "search", "expand", "body", "data", "json",
            "include_response_headers", "max_pages",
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

    def _discover_roots_from_config(self, config: Dict[str, Any]) -> List[str]:
        raw = config.get("discover_roots") if isinstance(config, dict) else None
        if raw in (None, ""):
            roots = list(self.DEFAULT_DISCOVER_ROOTS)
        elif isinstance(raw, str):
            roots = [self._normalize_root(item.strip()) for item in raw.split(",") if item.strip() or item == ""]
        elif isinstance(raw, list):
            roots = [self._normalize_root(item) for item in raw]
        else:
            raise ConfigError("discover_roots must be a comma-separated string or list")
        deduped: List[str] = []
        for root in roots:
            if root not in deduped:
                deduped.append(root)
        return deduped

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _service_document_path(self, root: str) -> str:
        base = self.config.get("odata_base_path", self.DEFAULT_ODATA_BASE_PATH).rstrip("/")
        root_clean = self._normalize_root(root)
        return f"{base}/{root_clean}" if root_clean else base

    def _metadata_path(self, root: str) -> str:
        return f"{self._service_document_path(root)}/$metadata"

    def _entity_set_path(self, root: str, entity_set: str) -> str:
        entity_clean = str(entity_set).strip("/")
        if not entity_clean:
            raise ConfigError("entity_set must not be empty")
        return f"{self._service_document_path(root)}/{entity_clean}"

    def _build_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(f"{self.config['base_url'].rstrip('/')}/", path.lstrip("/")) if self.config else urljoin("/", path.lstrip("/"))

    def _append_query(self, url: str, params: Dict[str, Any]) -> str:
        parsed = urlparse(url)
        merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in (params or {}).items():
            if value is not None:
                merged[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))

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

    def _service_document_names(self, body: Any) -> List[str]:
        names: List[str] = []
        if isinstance(body, dict) and isinstance(body.get("value"), list):
            for item in body["value"]:
                if isinstance(item, dict):
                    name = item.get("name") or item.get("title") or item.get("url")
                    if name:
                        names.append(str(name))
        return names

    def _metadata_entity_names(self, text: str) -> List[str]:
        import re

        names = re.findall(r'EntitySet\s+Name="([^"]+)"', text or "")
        if names:
            return names
        return re.findall(r'<EntitySet[^>]+Name="([^"]+)"', text or "")

    def _odata_meta_key_to_snake(self, key: str) -> str:
        mapping = {
            "@odata.context": "odata_context",
            "@odata.count": "odata_count",
            "@odata.nextLink": "odata_next_link",
            "@odata.deltaLink": "odata_delta_link",
        }
        return mapping.get(key, key.replace("@", "").replace(".", "_"))

    def _looks_like_json(self, content_type: str, text: str) -> bool:
        if content_type.endswith("/json") or content_type.endswith("+json"):
            return True
        stripped = (text or "").strip()
        return stripped.startswith("{") or stripped.startswith("[")

    def _response_preview(self, response: requests.Response) -> str:
        content_type = response.headers.get("Content-Type", "")
        if self._looks_like_json(content_type, response.text) or content_type.startswith("text/") or "xml" in content_type.lower():
            return response.text[:1000]
        return (response.content or b"")[:128].hex()

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        return {
            "code": getattr(exc, "code", "exception"),
            "message": str(exc) or getattr(exc, "code", "exception"),
            "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {},
        }

    def _sanitize_headers(self, headers: Any) -> Dict[str, Any]:
        sanitized: Dict[str, Any] = {}
        for key, value in dict(headers or {}).items():
            key_str = str(key)
            lowered = key_str.lower()
            if lowered in self.REDACTED_KEYS or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password", "session")):
                sanitized[key_str] = "***"
            else:
                sanitized[key_str] = value
        return sanitized

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            sanitized = {}
            for key, nested_value in value.items():
                nested_key = str(key)
                if nested_key.lower() == "headers":
                    sanitized[nested_key] = self._sanitize_headers(nested_value)
                else:
                    sanitized[nested_key] = self._sanitize_for_log(nested_value, key_name=nested_key)
            return sanitized
        if isinstance(value, list):
            return [self._sanitize_for_log(item, key_name=key_name) for item in value]
        if any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password", "session")):
            return "***" if value not in (None, "") else value
        return value

    def _resolve_nested_env_values(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_nested_env_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_nested_env_values(v) for v in value]
        return AuthManager.resolve_env(value)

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

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

    def _build_base_url(self, config: Dict[str, Any]) -> str:
        base_url = str(config.get("base_url") or "").strip().rstrip("/")
        if base_url:
            if not base_url.startswith(("https://", "http://")):
                raise ConfigError("base_url must start with http:// or https://")
            return base_url
        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("host or base_url is required")
        port = self._coerce_int(config.get("port", self.DEFAULT_PORT), field="port", minimum=1, maximum=65535)
        use_tls = self._coerce_bool(config.get("use_tls", config.get("tls", True)), field="use_tls")
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}"

    def _resolve_auth_mode(self, auth_mode: str, config: Dict[str, Any]) -> str:
        if auth_mode != "auto":
            return auth_mode
        if config.get("api_key") not in (None, "") or config.get("api_token") not in (None, ""):
            return "api_key_header"
        if config.get("pat_token") not in (None, "") or config.get("personal_access_token") not in (None, ""):
            return "pat"
        if config.get("access_token") not in (None, "") or config.get("token") not in (None, ""):
            return "bearer"
        if config.get("session_id") not in (None, "") or config.get("session_cookie") not in (None, ""):
            return "session"
        if (config.get("username") not in (None, "") or config.get("user") not in (None, "")) and (config.get("password") not in (None, "") or config.get("passwd") not in (None, "")):
            return "basic"
        return "none"

    def _normalize_path(self, path: str) -> str:
        value = str(path or "").strip()
        if not value:
            raise ConfigError("path must not be empty")
        if not value.startswith("/"):
            value = "/" + value
        return value.rstrip("/") or "/"

    def _normalize_root(self, root: Any) -> str:
        if root in (None, ""):
            return ""
        return str(root).strip("/")

    def _preview_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        preview = dict(request_spec)
        preview["url"] = self._append_query(preview["url"], preview.get("params") or {})
        preview["params"] = None
        preview["headers"] = self._sanitize_headers(preview.get("headers") or {})
        preview["json"] = self._sanitize_for_log(preview.get("json"))
        preview["data"] = self._sanitize_for_log(preview.get("data"))
        return preview

    def _path_for_mode(self, mode: str, *, root: str) -> str:
        if mode == "metadata":
            return self._metadata_path(root)
        if mode == "service_document":
            return self._service_document_path(root)
        return self._service_document_path(root)

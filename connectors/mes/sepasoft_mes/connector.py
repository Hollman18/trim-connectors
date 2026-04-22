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


class SepasoftMesConnector(BaseConnector):
    connector_id = "sepasoft_mes"
    auth_type = "credentials"
    category = "mes"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_IGNITION_HTTPS_PORT = 8043
    DEFAULT_IGNITION_HTTP_PORT = 8088
    DEFAULT_GATEWAY_HEALTH_PATH = "/StatusPing"
    DEFAULT_WEBDEV_RESOURCE_PATH = "/system/webdev/{project}"
    DEFAULT_API_PREFIX = "/api/v1"
    DEFAULT_HEALTH_PATH = "/health"
    DEFAULT_CAPABILITIES_PATH = "/mes/capabilities"
    DEFAULT_READ_PATH = "/mes/read"
    DEFAULT_DISCOVER_PATH = "/mes/discover"
    DEFAULT_RECORD_PATH_CANDIDATES = [
        "records",
        "results",
        "data.records",
        "data.results",
        "items",
        "data.items",
        "rows",
        "data.rows",
        "payload.records",
        "payload.results",
    ]
    DEFAULT_NEXT_LINK_CANDIDATES = [
        "@odata.nextLink",
        "next",
        "next_link",
        "links.next",
        "paging.next",
        "metadata.next",
        "page.next",
    ]
    VALID_INTEGRATION_MODES = {"webdev", "custom_http"}
    VALID_AUTH_MODES = {"auto", "basic", "bearer", "session", "api_key_header", "none"}
    VALID_OPERATIONS = {"resource", "request"}
    REDACTED_HEADER_KEYS = {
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
                    "Accept": str(normalized.get("accept") or "application/json, text/plain;q=0.9, */*;q=0.8"),
                    "User-Agent": str(normalized.get("user_agent") or "trim-connectors-sepasoft-mes/1.0"),
                }
            )
            session.headers.update(self._coerce_mapping(normalized.get("headers"), field="headers"))

            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = self._coerce_float(
                normalized.get("retry_total_time_budget_seconds", max(float(self.timeout_seconds), 5.0)),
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
            if auth.get("basic_auth"):
                session.auth = auth["basic_auth"]
            if auth.get("authorization_header"):
                session.headers["Authorization"] = str(auth["authorization_header"])
            for key, value in auth.get("extra_headers", {}).items():
                session.headers[str(key)] = str(value)
            for key, value in auth.get("cookies", {}).items():
                session.cookies.set(str(key), str(value))

            self.config = normalized
            self.auth_mode = auth["mode"]
            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "gateway_health_url": normalized["gateway_health_url"],
                "healthcheck_url": normalized.get("healthcheck_url"),
                "capabilities_url": normalized.get("capabilities_url"),
                "read_url": normalized["read_url"],
                "discover_url": normalized.get("discover_url"),
                "default_params": self._coerce_mapping(normalized.get("default_params"), field="default_params"),
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            self.source(
                host=normalized["base_url"],
                source_type="mes",
                vendor="sepasoft",
                extra={
                    "integration_mode": normalized["integration_mode"],
                    "project": normalized.get("project"),
                    "gateway_health_url": normalized["gateway_health_url"],
                    "healthcheck_url": normalized.get("healthcheck_url"),
                    "read_url": normalized["read_url"],
                    "discover_url": normalized.get("discover_url"),
                    "auth_mode": auth["mode"],
                },
            )
            log_event(
                "info",
                "sepasoft_mes.connect.success",
                connector=self.connector_id,
                base_url=normalized["base_url"],
                integration_mode=normalized["integration_mode"],
                read_url=normalized["read_url"],
                discover_url=normalized.get("discover_url"),
                auth_mode=auth["mode"],
                driver=self._driver_name,
                headers=self._sanitize_headers(session.headers),
            )
            self.connected = True

            if normalized.get("dry_run"):
                return True
            if normalized.get("preflight_on_connect", True):
                self._request_once(
                    {
                        "mode": "gateway_health",
                        "method": "GET",
                        "url": normalized["gateway_health_url"],
                        "params": {},
                        "headers": {},
                        "json": None,
                        "data": None,
                        "timeout": normalized["connect_timeout_seconds"],
                        "response_mode": "text",
                        "record_path": None,
                        "include_response_headers": False,
                        "text_truncate_at": 2000,
                        "binary_preview_bytes": 0,
                        "max_pages": 1,
                    },
                    allowed_statuses={200, 204},
                )
            return True
        except Exception as exc:
            log_event(
                "error",
                "sepasoft_mes.connect.failed",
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
        source = self._last_source or self.source(source_type="mes", vendor="sepasoft")
        try:
            effective = self._apply_profile(self._resolve_nested_env_values(dict(query or {})))
            if self._coerce_bool(effective.get("dry_run", False), field="dry_run"):
                request_spec = self._build_request_spec(effective, allow_unconnected=True)
                return self.ok(
                    source,
                    "raw",
                    [{
                        "operation": request_spec["mode"],
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    {"mode": "dry_run", "request": self._preview_request_spec(request_spec)},
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective)
            records, metadata = self._execute_request(request_spec)
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "sepasoft_mes.read.failed",
                connector=self.connector_id,
                source=source,
                error=self._sanitize_for_log(error_payload),
                query=self._sanitize_for_log(query),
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
        source = self._last_source or self.source(source_type="mes", vendor="sepasoft")
        try:
            self._ensure_connected()
            if self._coerce_bool(self.config.get("dry_run", False), field="dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "gateway_health_url": self.client["gateway_health_url"],
                        "healthcheck_url": self.client.get("healthcheck_url"),
                        "read_url": self.client["read_url"],
                        "discover_url": self.client.get("discover_url"),
                    }],
                    {"mode": "dry_run", "integration_mode": self.config.get("integration_mode")},
                    time.time() - start,
                )

            gateway_response = self._request_once(
                {
                    "mode": "gateway_health",
                    "method": "GET",
                    "url": self.client["gateway_health_url"],
                    "params": {},
                    "headers": {},
                    "json": None,
                    "data": None,
                    "timeout": self._coerce_float(self.config.get("connect_timeout_seconds", self.timeout_seconds), field="connect_timeout_seconds", minimum=0.001),
                    "response_mode": "text",
                    "record_path": None,
                    "include_response_headers": False,
                    "text_truncate_at": 2000,
                    "binary_preview_bytes": 0,
                    "max_pages": 1,
                },
                allowed_statuses={200, 204},
            )
            record: Dict[str, Any] = {
                "test": "connected",
                "gateway_status_code": gateway_response.status_code,
                "gateway_health_url": self.client["gateway_health_url"],
                "integration_mode": self.config.get("integration_mode"),
                "auth_mode": self.auth_mode,
            }
            metadata: Dict[str, Any] = {"driver": self._driver_name}

            health_url = self.client.get("healthcheck_url")
            if health_url:
                request_spec = {
                    "mode": "healthcheck",
                    "method": str(self.config.get("healthcheck_method", "GET")).upper(),
                    "url": health_url,
                    "params": self._coerce_mapping(self.config.get("healthcheck_params"), field="healthcheck_params"),
                    "headers": self._coerce_mapping(self.config.get("healthcheck_headers"), field="healthcheck_headers"),
                    "json": self.config.get("healthcheck_json"),
                    "data": self.config.get("healthcheck_data"),
                    "timeout": self._coerce_float(self.config.get("read_timeout_seconds", self.timeout_seconds), field="read_timeout_seconds", minimum=0.001),
                    "response_mode": str(self.config.get("healthcheck_response_mode", "auto")).lower(),
                    "record_path": self.config.get("healthcheck_record_path"),
                    "include_response_headers": False,
                    "text_truncate_at": 5000,
                    "binary_preview_bytes": 0,
                    "max_pages": 1,
                }
                health_response = self._request_once(request_spec, allowed_statuses={200, 204})
                health_payload = self._normalize_response(health_response, request_spec)
                record["healthcheck_status_code"] = health_response.status_code
                record["healthcheck_url"] = health_url
                if health_payload["records"]:
                    record["healthcheck_sample"] = health_payload["records"][0]
            return self.ok(source, "raw", [record], metadata, time.time() - start)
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
        source = self._last_source or self.source(source_type="mes", vendor="sepasoft")
        try:
            items: List[dict] = [{
                "type": "capabilities",
                "source": source,
                "integration_mode": self.config.get("integration_mode") if self.config else "webdev",
                "supported_operations": sorted(self.VALID_OPERATIONS),
                "auth_modes": sorted(self.VALID_AUTH_MODES),
                "notes": [
                    "This connector intentionally targets Sepasoft MES exposed northbound through Ignition Web Dev or another custom HTTP surface.",
                    "It does not call proprietary Sepasoft internals directly from outside the gateway; the gateway/project must publish the HTTP wrapper endpoints.",
                    "Remaining uncertainty is limited to real gateway/project paths, roles, credentials, and the exact resources exposed by the customer-specific wrapper.",
                ],
            }]
            profiles = sorted(self._profiles().keys())
            if profiles:
                items.append({
                    "type": "profiles",
                    "source": source,
                    "available_profiles": profiles,
                })
            if self.config:
                items.append({
                    "type": "configuration",
                    "source": source,
                    "gateway_health_url": self.config.get("gateway_health_url"),
                    "healthcheck_url": self.config.get("healthcheck_url"),
                    "capabilities_url": self.config.get("capabilities_url"),
                    "read_url": self.config.get("read_url"),
                    "discover_url": self.config.get("discover_url"),
                    "project": self.config.get("project"),
                    "integration_mode": self.config.get("integration_mode"),
                    "preflight_on_connect": self.config.get("preflight_on_connect"),
                })
            if not self.connected or not self.client:
                return items
            if self._coerce_bool(self.config.get("dry_run", False), field="dry_run"):
                items.append({
                    "type": "dry_run",
                    "source": source,
                    "hint": "Disable dry_run to inspect live Sepasoft wrapper endpoints.",
                })
                return items

            capabilities_url = self.client.get("capabilities_url")
            if capabilities_url:
                try:
                    capabilities_spec = {
                        "mode": "capabilities",
                        "operation": "capabilities",
                        "resource_path": capabilities_url,
                        "method": str(self.config.get("capabilities_method", "GET")).upper(),
                        "url": capabilities_url,
                        "params": self._coerce_mapping(self.config.get("capabilities_params"), field="capabilities_params"),
                        "headers": self._coerce_mapping(self.config.get("capabilities_headers"), field="capabilities_headers"),
                        "json": self.config.get("capabilities_json"),
                        "data": self.config.get("capabilities_data"),
                        "timeout": self._coerce_float(self.config.get("read_timeout_seconds", self.timeout_seconds), field="read_timeout_seconds", minimum=0.001),
                        "response_mode": str(self.config.get("capabilities_response_mode", "auto")).lower(),
                        "record_path": self.config.get("capabilities_record_path"),
                        "include_response_headers": False,
                        "text_truncate_at": 50000,
                        "binary_preview_bytes": 128,
                        "max_pages": 1,
                    }
                    response = self._request_once(capabilities_spec)
                    payload = self._normalize_response(response, capabilities_spec)
                    items.append({
                        "type": "capabilities_endpoint",
                        "source": source,
                        "status_code": response.status_code,
                        "url": capabilities_url,
                        "records": payload["records"][: int(self.config.get("discover_preview_limit", 50))],
                    })
                except Exception as exc:
                    items.append(self._discover_error_item("capabilities", exc, source, url=capabilities_url))

            discover_url = self.client.get("discover_url")
            if discover_url:
                try:
                    discover_spec = {
                        "mode": "discover",
                        "operation": "discover",
                        "resource_path": discover_url,
                        "method": str(self.config.get("discover_method", "POST")).upper(),
                        "url": discover_url,
                        "params": self._coerce_mapping(self.config.get("discover_params"), field="discover_params"),
                        "headers": self._coerce_mapping(self.config.get("discover_headers"), field="discover_headers"),
                        "json": self._build_discover_payload(),
                        "data": None,
                        "timeout": self._coerce_float(self.config.get("read_timeout_seconds", self.timeout_seconds), field="read_timeout_seconds", minimum=0.001),
                        "response_mode": str(self.config.get("discover_response_mode", "auto")).lower(),
                        "record_path": self.config.get("discover_record_path"),
                        "include_response_headers": False,
                        "text_truncate_at": 50000,
                        "binary_preview_bytes": 128,
                        "max_pages": 1,
                    }
                    response = self._request_once(discover_spec)
                    payload = self._normalize_response(response, discover_spec)
                    items.append({
                        "type": "discover_endpoint",
                        "source": source,
                        "status_code": response.status_code,
                        "url": discover_url,
                        "records": payload["records"][: int(self.config.get("discover_preview_limit", 50))],
                    })
                except Exception as exc:
                    items.append(self._discover_error_item("discover", exc, source, url=discover_url))
            elif not capabilities_url:
                items.append({
                    "type": "limitations",
                    "source": source,
                    "note": "No capabilities_url or discover_url configured; discovery is limited to configuration-level guidance.",
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["integration_mode"] = str(normalized.get("integration_mode") or ("webdev" if normalized.get("project") else "custom_http")).strip().lower()
        if normalized["integration_mode"] not in self.VALID_INTEGRATION_MODES:
            raise ConfigError("integration_mode must be webdev or custom_http")
        normalized["base_url"] = self._build_base_url(normalized)
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.001)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.001)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["preflight_on_connect"] = self._coerce_bool(normalized.get("preflight_on_connect", True), field="preflight_on_connect")
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", 100), field="default_limit", minimum=1, maximum=10000)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", 10), field="max_pages", minimum=1)
        normalized["discover_preview_limit"] = self._coerce_int(normalized.get("discover_preview_limit", 50), field="discover_preview_limit", minimum=1)
        normalized["project"] = self._optional_string(normalized.get("project"))
        normalized["auth_mode"] = self._resolve_auth_mode(str(normalized.get("auth_mode") or "auto").strip().lower(), normalized)

        resource_path = normalized.get("webdev_resource_path")
        if resource_path:
            resource_path = str(resource_path)
        elif normalized["integration_mode"] == "webdev":
            if not normalized["project"]:
                raise ConfigError("project is required when integration_mode=webdev unless webdev_resource_path is provided")
            resource_path = self.DEFAULT_WEBDEV_RESOURCE_PATH.format(project=normalized["project"])
        else:
            resource_path = ""
        normalized["webdev_resource_path"] = resource_path
        normalized["api_prefix"] = str(normalized.get("api_prefix", self.DEFAULT_API_PREFIX if normalized["integration_mode"] == "webdev" else ""))

        normalized["gateway_health_url"] = self._resolve_endpoint_url(normalized["base_url"], "", "", normalized.get("gateway_health_path") or self.DEFAULT_GATEWAY_HEALTH_PATH)
        normalized["healthcheck_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, normalized["api_prefix"], normalized.get("healthcheck_path", self.DEFAULT_HEALTH_PATH if normalized["integration_mode"] == "webdev" else None))
        normalized["capabilities_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, normalized["api_prefix"], normalized.get("capabilities_path", self.DEFAULT_CAPABILITIES_PATH if normalized["integration_mode"] == "webdev" else None))
        normalized["read_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, normalized["api_prefix"], normalized.get("read_path") or self.DEFAULT_READ_PATH)
        normalized["discover_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, normalized["api_prefix"], normalized.get("discover_path", self.DEFAULT_DISCOVER_PATH if normalized["integration_mode"] == "webdev" else None))

        for field_name, default in [
            ("read_method", "POST"),
            ("healthcheck_method", "GET"),
            ("capabilities_method", "GET"),
            ("discover_method", "POST"),
        ]:
            normalized[field_name] = str(normalized.get(field_name, default)).upper()
            if normalized[field_name] not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
                raise ConfigError(f"{field_name} must be a standard HTTP method")

        return normalized

    def _build_auth(self, config: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(config.get("auth_mode") or "none")
        if mode == "none":
            return {"mode": "none"}
        if mode == "basic":
            username = config.get("username") or config.get("user")
            password = config.get("password") or config.get("passwd")
            if username in (None, "") or password in (None, ""):
                raise AuthError("username/user and password/passwd are required for auth_mode=basic")
            return {"mode": "basic", "basic_auth": (str(username), str(password))}
        if mode == "bearer":
            token = config.get("access_token") or config.get("token")
            if token in (None, ""):
                raise AuthError("access_token/token is required for auth_mode=bearer")
            return {"mode": "bearer", "authorization_header": f"Bearer {str(token)}"}
        if mode == "session":
            cookie_name = str(config.get("session_cookie_name") or "JSESSIONID")
            session_id = config.get("session_id") or config.get("session_cookie") or config.get(cookie_name)
            if session_id in (None, ""):
                raise AuthError("session_id/session_cookie is required for auth_mode=session")
            cookies = {cookie_name: str(session_id)}
            return {"mode": "session", "cookies": cookies}
        if mode == "api_key_header":
            header_name = str(config.get("api_key_header") or config.get("header_name") or "X-API-Key")
            api_key = config.get("api_key") or config.get("api_token")
            if api_key in (None, ""):
                raise AuthError("api_key/api_token is required for auth_mode=api_key_header")
            return {"mode": "api_key_header", "extra_headers": {header_name: str(api_key)}}
        raise AuthError(f"Unsupported auth_mode: {mode}")

    def _build_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        operation = self._resolve_operation(query)
        if operation == "request":
            return self._build_generic_request_spec(query)
        return self._build_resource_request_spec(query)

    def _build_resource_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        headers = self._merged_headers(query)
        params = self._merged_params(query)
        limit = self._coerce_int(query.get("limit", self.config.get("default_limit", 100)), field="limit", minimum=1, maximum=10000)
        offset = self._coerce_int(query.get("offset", 0), field="offset", minimum=0)
        payload = self._build_resource_payload(query, limit=limit, offset=offset)
        response_mode = str(query.get("response_mode", self.config.get("response_mode", "auto"))).lower()
        if response_mode not in {"auto", "json", "text", "binary"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")
        return {
            "mode": "resource",
            "operation": "resource",
            "resource": payload.get("resource"),
            "resource_path": str(query.get("path") or query.get("endpoint") or self.client["read_url"] if self.client else self.config["read_url"]),
            "method": str(query.get("method", self.config.get("read_method", "POST"))).upper(),
            "url": str(query.get("path") or query.get("endpoint") or self.client["read_url"] if self.client else self.config["read_url"]),
            "params": params,
            "headers": headers,
            "json": payload if query.get("data") in (None, "") and query.get("body") in (None, "") else query.get("json", payload),
            "data": query.get("body") or query.get("data"),
            "timeout": self._coerce_float(query.get("timeout_seconds", self.config.get("read_timeout_seconds", self.timeout_seconds)), field="timeout_seconds", minimum=0.001),
            "response_mode": response_mode,
            "record_path": query.get("record_path") or self.config.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 50000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": self._coerce_int(query.get("max_pages", self.config.get("max_pages", 10)), field="max_pages", minimum=1),
            "pagination_mode": str(query.get("pagination_mode", self.config.get("pagination_mode", "auto"))).lower(),
            "pagination_next_path": query.get("pagination_next_path") or self.config.get("pagination_next_path"),
            "pagination_cursor_param": query.get("pagination_cursor_param") or self.config.get("pagination_cursor_param"),
            "limit": limit,
            "offset": offset,
        }

    def _build_generic_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        path = str(query.get("path") or query.get("endpoint") or "").strip()
        if not path:
            raise ConfigError("path/endpoint is required for operation=request")
        response_mode = str(query.get("response_mode", "auto")).lower()
        if response_mode not in {"auto", "json", "text", "binary"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")
        return {
            "mode": "request",
            "operation": "request",
            "resource_path": path,
            "method": str(query.get("method") or ("GET" if query.get("body") in (None, "") and query.get("json") is None else "POST")).upper(),
            "url": self._build_url(path) if not path.startswith(("http://", "https://")) else path,
            "params": self._merged_params(query),
            "headers": self._merged_headers(query),
            "json": query.get("json"),
            "data": query.get("body") or query.get("data"),
            "timeout": self._coerce_float(query.get("timeout_seconds", self.config.get("read_timeout_seconds", self.timeout_seconds)), field="timeout_seconds", minimum=0.001),
            "response_mode": response_mode,
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 50000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": self._coerce_int(query.get("max_pages", 1), field="max_pages", minimum=1),
            "pagination_mode": str(query.get("pagination_mode", self.config.get("pagination_mode", "none"))).lower(),
            "pagination_next_path": query.get("pagination_next_path") or self.config.get("pagination_next_path"),
            "pagination_cursor_param": query.get("pagination_cursor_param") or self.config.get("pagination_cursor_param"),
        }

    def _execute_request(self, request_spec: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        pages_fetched = 0
        page_summaries: List[dict] = []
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
            "resource": request_spec.get("resource"),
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
        next_cursor = metadata.get("next_cursor")
        if next_cursor:
            next_request = dict(current_request)
            next_request["json"] = dict(next_request.get("json") or {})
            cursor_field = current_request.get("pagination_cursor_param") or "cursor"
            next_request["json"][cursor_field] = next_cursor
            return next_request
        if current_request.get("mode") == "resource":
            next_request = dict(current_request)
            next_request["json"] = dict(next_request.get("json") or {})
            limit = int(next_request.get("limit") or next_request["json"].get("limit") or self.config.get("default_limit", 100))
            offset = int(next_request["json"].get("offset") or 0)
            next_request["json"]["offset"] = offset + limit
            next_request["offset"] = offset + limit
            return next_request
        return None

    def _request_once(self, request_spec: Dict[str, Any], allowed_statuses: Optional[set[int]] = None) -> requests.Response:
        if not isinstance(self.client, dict):
            raise ConfigError("Connector is not connected")
        session: requests.Session = self.client["session"]
        method = request_spec["method"]
        url = self._append_query(request_spec["url"], request_spec.get("params") or {})

        def _do_request():
            try:
                response = session.request(
                    method,
                    url,
                    headers=request_spec.get("headers"),
                    data=request_spec.get("data"),
                    json=request_spec.get("json"),
                    timeout=request_spec["timeout"],
                )
            except requests.exceptions.Timeout as exc:
                raise TransientConnectionError(f"Sepasoft MES request timed out", details={"url": url, "mode": request_spec.get("mode")}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError(f"Sepasoft MES connection failed", details={"url": url, "mode": request_spec.get("mode")}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError(f"Sepasoft MES TLS/SSL error", details={"url": url, "mode": request_spec.get("mode")}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError(f"Sepasoft MES HTTP client error", details={"url": url, "mode": request_spec.get("mode"), "error": str(exc)}) from exc

            self._raise_for_status(response, method, url, context=str(request_spec.get("mode") or "request"), allowed_statuses=allowed_statuses)
            return response

        log_event(
            "info",
            "sepasoft_mes.request",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=url,
            headers=self._sanitize_headers(request_spec.get("headers") or {}),
        )
        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "sepasoft_mes.response",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=response.url,
            status_code=response.status_code,
            attempts=meta["attempts"],
            elapsed_seconds=meta["elapsed_seconds"],
        )
        return response

    def _raise_for_status(self, response: requests.Response, method: str, url: str, *, context: str, allowed_statuses: Optional[set[int]] = None) -> None:
        allowed_statuses = allowed_statuses or set()
        if response.status_code in allowed_statuses or 200 <= response.status_code < 400:
            return
        details = {
            "context": context,
            "method": method,
            "url": url,
            "status_code": response.status_code,
            "reason": response.reason,
            "response_headers": dict(response.headers),
            "response_preview": self._response_preview(response),
        }
        if response.status_code in {401, 403}:
            raise AuthError(f"HTTP {response.status_code} authentication/authorization error", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError("HTTP 404 endpoint not found", details=details)
        if response.status_code == 409:
            raise PermanentConnectionError("HTTP 409 conflict", details=details)
        if response.status_code == 422:
            raise PermanentConnectionError("HTTP 422 validation error", details=details)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after is not None:
                details["retry_after"] = retry_after
            raise RateLimitError("HTTP 429 rate limit exceeded", details=details)
        if response.status_code in {408, 425, 502, 503, 504} or 500 <= response.status_code <= 599:
            raise TransientConnectionError(f"HTTP {response.status_code} transient server error", details=details)
        if 400 <= response.status_code <= 499:
            raise PermanentConnectionError(f"HTTP {response.status_code} client error", details=details)
        raise ReadError(f"Unexpected HTTP status {response.status_code}", details=details)

    def _normalize_response(self, response: requests.Response, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        response_mode = request_spec.get("response_mode", "auto")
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
        metadata.update(self._extract_metadata(body, request_spec))
        return {"records": records, "metadata": metadata, "content_type": content_type, "raw_body": body}

    def _extract_records(self, body: Any, record_path: Optional[str]) -> List[dict]:
        payload = body
        if record_path:
            payload = self._extract_path(body, str(record_path))
        elif isinstance(body, dict):
            for candidate in self.DEFAULT_RECORD_PATH_CANDIDATES:
                extracted = self._extract_path(body, candidate)
                if isinstance(extracted, list):
                    payload = extracted
                    break
                if isinstance(extracted, dict):
                    payload = [extracted]
                    break
            else:
                if isinstance(body.get("value"), list):
                    payload = body["value"]
                elif isinstance(body.get("value"), dict):
                    payload = [body["value"]]
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _extract_metadata(self, body: Any, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(body, dict):
            for key in ["@odata.context", "@odata.count", "total", "count", "page", "page_size"]:
                if key in body:
                    metadata[self._meta_key_to_snake(key)] = body[key]
            next_link = None
            search_paths = []
            if request_spec.get("pagination_next_path"):
                search_paths.append(str(request_spec["pagination_next_path"]))
            search_paths.extend(self.DEFAULT_NEXT_LINK_CANDIDATES)
            for path in search_paths:
                value = self._extract_path(body, path)
                if value not in (None, ""):
                    next_link = value
                    break
            if next_link not in (None, ""):
                metadata["has_more"] = True
                if isinstance(next_link, str):
                    metadata["next_link"] = next_link
                else:
                    metadata["next_cursor"] = next_link
            elif isinstance(body.get("records"), list) or isinstance(body.get("results"), list) or isinstance(body.get("value"), list):
                if request_spec.get("mode") == "resource":
                    items = self._extract_records(body, request_spec.get("record_path"))
                    limit = int(request_spec.get("limit") or 0)
                    metadata["has_more"] = bool(limit and len(items) >= limit and self._coerce_bool(request_spec.get("pagination_mode", "auto") != "none", field="pagination_flag"))
                else:
                    metadata["has_more"] = False
        return metadata

    def _build_resource_payload(self, query: Dict[str, Any], *, limit: int, offset: int) -> Dict[str, Any]:
        resource = query.get("resource") or query.get("dataset") or query.get("entity") or query.get("operation_name")
        if resource in (None, ""):
            raise ConfigError("resource/dataset/entity/operation_name is required for operation=resource")
        payload: Dict[str, Any] = {
            "resource": resource,
            "limit": limit,
            "offset": offset,
        }
        for key in [
            "action",
            "scope",
            "site",
            "area",
            "line",
            "cell",
            "equipment",
            "since",
            "until",
            "cursor",
            "include_schema",
            "include_totals",
            "response_shape",
        ]:
            if query.get(key) not in (None, ""):
                payload[key] = query[key]
        if query.get("fields") not in (None, ""):
            if not isinstance(query["fields"], list):
                raise ConfigError("fields must be a list")
            payload["fields"] = query["fields"]
        for key in ["filters", "sort", "options", "context"]:
            if query.get(key) not in (None, ""):
                if not isinstance(query[key], dict):
                    raise ConfigError(f"{key} must be an object")
                payload[key] = query[key]
        if query.get("payload") not in (None, ""):
            payload.update(self._coerce_mapping(query.get("payload"), field="payload"))
        return payload

    def _build_discover_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {}
        for key in ["discover_scope", "discover_site", "discover_area", "discover_line", "discover_equipment", "discover_resource_type"]:
            if self.config.get(key) not in (None, ""):
                payload[key.replace("discover_", "")] = self.config[key]
        if self.config.get("discover_filters") not in (None, ""):
            payload["filters"] = self._coerce_mapping(self.config.get("discover_filters"), field="discover_filters")
        return payload

    def _discover_error_item(self, phase: str, exc: Exception, source: Dict[str, Any], *, url: Optional[str] = None) -> Dict[str, Any]:
        error_payload = self._error_payload(exc)
        item = {
            "type": "endpoint_error",
            "phase": phase,
            "source": source,
            "error": error_payload,
        }
        if url not in (None, ""):
            item["url"] = url
        return item

    def _resolve_operation(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("operation") or query.get("mode") or "").strip().lower()
        if explicit:
            if explicit not in self.VALID_OPERATIONS:
                raise ConfigError(f"operation must be one of: {', '.join(sorted(self.VALID_OPERATIONS))}")
            return explicit
        if any(query.get(key) not in (None, "") for key in ("resource", "dataset", "entity", "operation_name")):
            return "resource"
        return "resource"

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
            "operation", "mode", "path", "endpoint", "method", "params", "headers", "json", "body", "data",
            "resource", "dataset", "entity", "operation_name", "action", "scope", "site", "area", "line", "cell",
            "equipment", "since", "until", "cursor", "fields", "filters", "sort", "options", "context", "payload",
            "limit", "offset", "response_mode", "record_path", "include_response_headers", "max_pages",
            "pagination_mode", "pagination_next_path", "pagination_cursor_param", "include_schema", "include_totals",
            "response_shape", "timeout_seconds",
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

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _merged_headers(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base_headers = dict(self.client["session"].headers) if isinstance(self.client, dict) else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))
        return headers

    def _merged_params(self, query: Dict[str, Any]) -> Dict[str, Any]:
        params = dict(self.client.get("default_params", {})) if isinstance(self.client, dict) else {}
        params.update(self._coerce_mapping(query.get("params"), field="query.params"))
        return params

    def _resolve_nested_env_values(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_nested_env_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_nested_env_values(v) for v in value]
        return AuthManager.resolve_env(value)

    def _build_base_url(self, config: Dict[str, Any]) -> str:
        base_url = str(config.get("base_url") or "").strip().rstrip("/")
        if base_url:
            if not base_url.startswith(("http://", "https://")):
                raise ConfigError("base_url must start with http:// or https://")
            return base_url
        host = str(config.get("host") or "").strip()
        if not host:
            raise ConfigError("host or base_url is required")
        use_tls = self._coerce_bool(config.get("use_tls", config.get("tls", True)), field="use_tls")
        default_port = self.DEFAULT_IGNITION_HTTPS_PORT if use_tls else self.DEFAULT_IGNITION_HTTP_PORT
        port = self._coerce_int(config.get("port", default_port), field="port", minimum=1, maximum=65535)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}"

    def _resolve_auth_mode(self, auth_mode: str, config: Dict[str, Any]) -> str:
        aliases = {
            "token": "bearer",
            "access_token": "bearer",
            "cookie": "session",
            "apikey": "api_key_header",
            "api_key": "api_key_header",
        }
        auth_mode = aliases.get(auth_mode, auth_mode)
        if auth_mode == "auto":
            if config.get("api_key") not in (None, "") or config.get("api_token") not in (None, ""):
                return "api_key_header"
            if config.get("access_token") not in (None, "") or config.get("token") not in (None, ""):
                return "bearer"
            if config.get("session_id") not in (None, "") or config.get("session_cookie") not in (None, ""):
                return "session"
            if (config.get("username") not in (None, "") or config.get("user") not in (None, "")) and (config.get("password") not in (None, "") or config.get("passwd") not in (None, "")):
                return "basic"
            return "none"
        if auth_mode not in self.VALID_AUTH_MODES:
            raise ConfigError("auth_mode must be one of: auto, basic, bearer, session, api_key_header, none")
        return auth_mode

    def _resolve_endpoint_url(self, base_url: str, resource_path: str, api_prefix: str, endpoint_path: Optional[str]) -> Optional[str]:
        if endpoint_path in (None, ""):
            return None
        text = str(endpoint_path)
        if text.startswith(("http://", "https://")):
            return text
        combined = self._join_url_path(resource_path, api_prefix, text)
        return self._absolute_url(base_url, combined)

    def _build_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(f"{self.config['base_url'].rstrip('/')}/", path.lstrip("/")) if self.config else urljoin("/", path.lstrip("/"))

    def _absolute_url(self, base_url: str, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))

    def _join_url_path(self, *parts: Optional[str]) -> str:
        cleaned = []
        for part in parts:
            if part in (None, ""):
                continue
            text = str(part)
            if text == "/":
                continue
            cleaned.append(text.strip("/"))
        return "/" + "/".join(cleaned) if cleaned else "/"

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
                except (ValueError, IndexError):
                    return None
            if isinstance(current, dict) and part in current:
                current = current[part]
                continue
            return None
        return current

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
            if lowered in self.REDACTED_HEADER_KEYS or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password", "session")):
                sanitized[key_str] = "***"
            else:
                sanitized[key_str] = value
        return sanitized

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            sanitized = {}
            for key, nested in value.items():
                nested_key = str(key)
                if nested_key.lower() == "headers":
                    sanitized[nested_key] = self._sanitize_headers(nested)
                else:
                    sanitized[nested_key] = self._sanitize_for_log(nested, key_name=nested_key)
            return sanitized
        if isinstance(value, list):
            return [self._sanitize_for_log(item, key_name=key_name) for item in value]
        if any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password", "session")):
            return "***" if value not in (None, "") else value
        return value

    def _preview_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        preview = dict(request_spec)
        preview["url"] = self._append_query(preview["url"], preview.get("params") or {})
        preview["params"] = None
        preview["headers"] = self._sanitize_headers(preview.get("headers") or {})
        preview["json"] = self._sanitize_for_log(preview.get("json"))
        preview["data"] = self._sanitize_for_log(preview.get("data"))
        return preview

    def _meta_key_to_snake(self, key: str) -> str:
        return key.replace("@", "").replace(".", "_")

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
            if normalized in {"1", "true", "yes", "y", "on"}:
                return True
            if normalized in {"0", "false", "no", "n", "off", ""}:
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

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

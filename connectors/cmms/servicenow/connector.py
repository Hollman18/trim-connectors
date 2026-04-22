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


class ServiceNowConnector(BaseConnector):
    connector_id = "servicenow"
    auth_type = "oauth2"
    category = "cmms"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_LIMIT = 100
    MAX_LIMIT = 10000
    DEFAULT_MAX_PAGES = 10
    DEFAULT_SYS_DICTIONARY_FIELDS = [
        "name",
        "element",
        "column_label",
        "internal_type",
        "max_length",
        "mandatory",
        "reference",
        "read_only",
        "active",
    ]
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
            session.headers.update({
                "Accept": "application/json",
                "User-Agent": normalized["user_agent"],
                "Content-Type": "application/json",
            })
            session.headers.update(self._coerce_mapping(normalized.get("headers"), field="headers"))
            session.verify = normalized["verify_tls"]
            if auth_payload.get("authorization_header"):
                session.headers["Authorization"] = str(auth_payload["authorization_header"])
            if auth_payload.get("requests_auth"):
                session.auth = auth_payload["requests_auth"]

            self.config = normalized
            self._auth_mode = auth_payload["auth_mode"]
            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "api_base_url": normalized["api_base_url"],
                "token_response": auth_payload.get("token_response", {}),
                "auth_mode": auth_payload["auth_mode"],
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            self.source(
                host=self.client["base_url"],
                source_type="cmms",
                vendor="servicenow",
                extra={
                    "auth_mode": self._auth_mode,
                    "instance": self.client["base_url"],
                },
            )
            self.connected = True

            if not normalized.get("dry_run", False) and self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight"):
                self._preflight_connection()

            log_event(
                "info",
                "servicenow.connect.success",
                connector=self.connector_id,
                base_url=self.client["base_url"],
                auth_mode=self._auth_mode,
                headers=self._sanitize_headers(session.headers),
            )
            return True
        except Exception as exc:
            classified = self._classify_exception(exc)
            self._last_connect_error = self._error_payload(classified)
            log_event(
                "error",
                "servicenow.connect.failed",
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
        source = self._last_source or self.source(source_type="cmms", vendor="servicenow")
        try:
            effective_query = self._apply_profile(self._resolve_nested_env_values(dict(query or {})))
            mode = self._resolve_read_mode(effective_query)
            if effective_query.get("dry_run", False):
                request_spec = self._build_request_spec(effective_query, mode=mode, allow_unconnected=True)
                metadata = {
                    "mode": "dry_run",
                    "operation": mode,
                    "request": self._preview_request(request_spec),
                }
                if effective_query.get("profile"):
                    metadata["profile"] = effective_query["profile"]
                return self.ok(
                    source,
                    "raw",
                    self._dry_run_records(effective_query, mode, request_spec),
                    metadata,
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
                "servicenow.read.failed",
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
        source = self._last_source or self.source(source_type="cmms", vendor="servicenow")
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
                        "base_url": self.client["base_url"],
                    }],
                    {},
                    time.time() - start,
                )

            test_table = str(self.config.get("test_table") or "sys_user").strip()
            params = {
                "sysparm_limit": 1,
                "sysparm_fields": "sys_id",
                "sysparm_exclude_reference_link": "true",
            }
            payload = self._request_json("GET", self._table_url(test_table), operation="test", params=params)
            records = self._extract_result_records(payload)
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "auth_mode": self._auth_mode,
                    "base_url": self.client["base_url"],
                    "test_table": test_table,
                    "record_count": len(records),
                }],
                {"request_url": self._append_query(self._table_url(test_table), params)},
                time.time() - start,
            )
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
        source = self._last_source or self.source(source_type="cmms", vendor="servicenow")
        items: List[dict] = []
        profiles = sorted(self._profiles().keys())
        if profiles:
            items.append({"type": "profiles", "available_profiles": profiles, "source": source})
        if not self.connected or not self.client:
            return items or [{"hint": "Connect first to inspect sys_db_object and sys_dictionary metadata."}]
        if self.config.get("dry_run", False):
            items.extend([
                {
                    "type": "capabilities",
                    "source": source,
                    "supports": ["table", "record", "describe"],
                    "notes": [
                        "read uses GET /api/now/table/{table}",
                        "discover uses sys_db_object for tables and sys_dictionary for fields",
                    ],
                },
                {
                    "type": "tables_preview",
                    "source": source,
                    "count": 3,
                    "tables": [
                        {"name": "incident", "label": "Incident", "super_class": "task"},
                        {"name": "alm_asset", "label": "Asset", "super_class": "cmdb"},
                        {"name": "cmdb_ci", "label": "Configuration Item", "super_class": "cmdb"},
                    ],
                },
            ])
            return items
        try:
            table_params = {
                "sysparm_fields": "name,label,super_class,sys_scope,provider_class,access",
                "sysparm_limit": self._coerce_int(self.config.get("discover_table_limit", 50), field="discover_table_limit", minimum=1, maximum=500),
                "sysparm_query": str(self.config.get("discover_table_query") or "nameISNOTEMPTY"),
                "sysparm_exclude_reference_link": "true",
            }
            payload = self._request_json("GET", self._table_url("sys_db_object"), operation="discover_tables", params=table_params)
            tables = self._extract_result_records(payload)
            items.append(
                {
                    "type": "tables_preview",
                    "source": source,
                    "count": len(tables),
                    "tables": tables,
                }
            )
            for table_name in self._normalize_string_list(self.config.get("discover_tables"))[:10]:
                items.append(self._describe_table_item(table_name, source))
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(self._classify_exception(exc)))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        auth_mode = str(normalized.get("auth_mode") or normalized.get("authentication") or "access_token").strip().lower()
        aliases = {
            "bearer": "access_token",
            "token": "access_token",
            "oauth2": "access_token" if normalized.get("access_token") else "oauth_password",
            "password": "oauth_password",
            "oauth2_password": "oauth_password",
            "refresh": "oauth_refresh",
            "oauth2_refresh": "oauth_refresh",
            "client_credentials": "oauth_client_credentials",
            "oauth2_client_credentials": "oauth_client_credentials",
        }
        auth_mode = aliases.get(auth_mode, auth_mode)
        if auth_mode not in {"basic", "access_token", "oauth_password", "oauth_refresh", "oauth_client_credentials"}:
            raise ConfigError("auth_mode must be one of: basic, access_token, oauth_password, oauth_refresh, oauth_client_credentials")
        normalized["auth_mode"] = auth_mode

        base_url = str(normalized.get("base_url") or normalized.get("instance_url") or normalized.get("url") or "").strip().rstrip("/")
        if not base_url:
            raise ConfigError("base_url/instance_url is required")
        if not base_url.startswith(("https://", "http://")):
            raise ConfigError("base_url/instance_url must start with https:// or http://")
        normalized["base_url"] = base_url
        normalized["api_base_url"] = str(normalized.get("api_base_url") or f"{base_url}/api/now/table").rstrip("/")
        normalized["token_url"] = str(normalized.get("token_url") or f"{base_url}/oauth_token.do").strip()

        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1, maximum=300)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1, maximum=100)
        normalized["user_agent"] = str(normalized.get("user_agent") or "trim-servicenow-connector/1.0")
        normalized["connect_preflight"] = self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight")
        normalized["default_display_value"] = self._normalize_display_value(normalized.get("default_display_value", "false"))

        if not normalized.get("dry_run", False):
            if auth_mode == "basic":
                self.require(normalized, ["username", "password"])
            elif auth_mode == "access_token":
                self.require(normalized, ["access_token"])
            elif auth_mode == "oauth_password":
                self.require(normalized, ["client_id", "client_secret", "username", "password"])
            elif auth_mode == "oauth_refresh":
                self.require(normalized, ["client_id", "client_secret", "refresh_token"])
            elif auth_mode == "oauth_client_credentials":
                self.require(normalized, ["client_id", "client_secret"])

        return normalized

    def _authenticate(self, config: Dict[str, Any]) -> Dict[str, Any]:
        if config.get("dry_run", False):
            return {
                "auth_mode": config["auth_mode"],
                "authorization_header": "Bearer dry-run-token" if config["auth_mode"] != "basic" else None,
                "requests_auth": ("dry-run-user", "dry-run-pass") if config["auth_mode"] == "basic" else None,
                "token_response": {"mode": "dry_run"},
            }

        auth_mode = config["auth_mode"]
        if auth_mode == "basic":
            return {
                "auth_mode": auth_mode,
                "requests_auth": (str(config["username"]), str(config["password"])),
                "token_response": {"source": "basic_auth"},
            }
        if auth_mode == "access_token":
            return {
                "auth_mode": auth_mode,
                "authorization_header": f"Bearer {config['access_token']}",
                "token_response": {"source": "provided_token"},
            }

        token_data: Dict[str, Any]
        if auth_mode == "oauth_password":
            token_data = {
                "grant_type": "password",
                "client_id": str(config["client_id"]),
                "client_secret": str(config["client_secret"]),
                "username": str(config["username"]),
                "password": str(config["password"]),
            }
        elif auth_mode == "oauth_refresh":
            token_data = {
                "grant_type": "refresh_token",
                "client_id": str(config["client_id"]),
                "client_secret": str(config["client_secret"]),
                "refresh_token": str(config["refresh_token"]),
            }
        else:
            token_data = {
                "grant_type": "client_credentials",
                "client_id": str(config["client_id"]),
                "client_secret": str(config["client_secret"]),
            }
        if config.get("scope") not in (None, ""):
            token_data["scope"] = config["scope"]

        response = self._request_token(config["token_url"], token_data, verify=config["verify_tls"])
        access_token = response.get("access_token")
        if not access_token:
            raise AuthError("ServiceNow token response did not include access_token", details=self._sanitize_for_log(response))
        return {
            "auth_mode": auth_mode,
            "authorization_header": f"Bearer {access_token}",
            "token_response": response,
        }

    def _request_token(self, token_url: str, token_data: Dict[str, Any], *, verify: bool) -> Dict[str, Any]:
        headers = {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}

        def _call():
            response = requests.post(token_url, data=token_data, headers=headers, timeout=self.timeout_seconds, verify=verify)
            self._raise_for_status(response, operation="oauth_token")
            return response

        response, _meta = self.with_retry(_call)
        try:
            payload = response.json()
        except Exception as exc:
            raise AuthError("ServiceNow token endpoint did not return JSON", details={"status_code": response.status_code, "url": response.url}) from exc
        if not isinstance(payload, dict):
            raise AuthError("ServiceNow token response must be a JSON object", details={"status_code": response.status_code, "url": response.url})
        return payload

    def _preflight_connection(self) -> None:
        params = {
            "sysparm_limit": 1,
            "sysparm_fields": "sys_id",
            "sysparm_exclude_reference_link": "true",
        }
        self._request_json("GET", self._table_url(str(self.config.get("test_table") or "sys_user")), operation="connect_preflight", params=params)

    def _build_request_spec(self, query: Dict[str, Any], *, mode: str, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()

        if mode == "table":
            table = str(query.get("table") or query.get("object") or self.config.get("default_table") or "").strip()
            if not table:
                raise ConfigError("table/object is required for ServiceNow table reads")
            sys_id = query.get("sys_id") or query.get("id")
            url = self._table_url(table, sys_id=str(sys_id) if sys_id not in (None, "") else None, allow_unconnected=allow_unconnected)
            params = self._build_table_params(query, include_pagination=sys_id in (None, ""))
            return {"mode": mode, "method": "GET", "url": url, "params": params, "headers": {}}

        if mode == "describe":
            table = str(query.get("table") or query.get("object") or "").strip()
            if not table:
                raise ConfigError("table/object is required for describe reads")
            params = {
                "sysparm_query": str(query.get("sysparm_query") or f"name={table}^elementISNOTEMPTY"),
                "sysparm_fields": ",".join(self._normalize_string_list(query.get("fields")) or self.DEFAULT_SYS_DICTIONARY_FIELDS),
                "sysparm_limit": self._coerce_int(query.get("limit", self.config.get("default_limit", self.DEFAULT_LIMIT)), field="limit", minimum=1, maximum=self.MAX_LIMIT),
                "sysparm_exclude_reference_link": "true",
            }
            return {"mode": mode, "method": "GET", "url": self._table_url("sys_dictionary", allow_unconnected=allow_unconnected), "params": params, "headers": {}}

        if mode == "tables":
            params = {
                "sysparm_query": str(query.get("sysparm_query") or "nameISNOTEMPTY"),
                "sysparm_fields": ",".join(self._normalize_string_list(query.get("fields")) or ["name", "label", "super_class", "sys_scope", "provider_class", "access"]),
                "sysparm_limit": self._coerce_int(query.get("limit", self.config.get("default_limit", self.DEFAULT_LIMIT)), field="limit", minimum=1, maximum=self.MAX_LIMIT),
                "sysparm_exclude_reference_link": "true",
            }
            return {"mode": mode, "method": "GET", "url": self._table_url("sys_db_object", allow_unconnected=allow_unconnected), "params": params, "headers": {}}

        raise ConfigError(f"Unsupported read mode: {mode}")

    def _build_table_params(self, query: Dict[str, Any], *, include_pagination: bool) -> Dict[str, Any]:
        params = self._coerce_mapping(query.get("params"), field="params")
        field_list = self._normalize_string_list(query.get("fields"))
        if field_list:
            params["sysparm_fields"] = ",".join(field_list)
        if query.get("sysparm_query") not in (None, ""):
            params["sysparm_query"] = str(query["sysparm_query"])
        elif query.get("query") not in (None, ""):
            params["sysparm_query"] = str(query["query"])
        params["sysparm_display_value"] = self._normalize_display_value(query.get("display_value", self.config.get("default_display_value", "false")))
        params["sysparm_exclude_reference_link"] = "true" if self._coerce_bool(query.get("exclude_reference_link", True), field="exclude_reference_link") else "false"
        if include_pagination:
            params["sysparm_limit"] = self._coerce_int(query.get("limit", self.config.get("default_limit", self.DEFAULT_LIMIT)), field="limit", minimum=1, maximum=self.MAX_LIMIT)
            if query.get("offset") not in (None, ""):
                params["sysparm_offset"] = self._coerce_int(query.get("offset"), field="offset", minimum=0)
            elif params.get("sysparm_offset") not in (None, ""):
                params["sysparm_offset"] = self._coerce_int(params["sysparm_offset"], field="sysparm_offset", minimum=0)
        return params

    def _execute_request(self, mode: str, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        if mode == "table":
            return self._execute_table_read(request_spec, query)
        payload = self._request_json(request_spec["method"], request_spec["url"], operation=mode, params=request_spec.get("params"))
        records = self._extract_result_records(payload)
        metadata = {
            "operation": mode,
            "request_url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            "record_count": len(records),
        }
        if mode == "describe":
            metadata["table"] = query.get("table") or query.get("object")
            metadata["field_count"] = len(records)
            metadata["scope"] = "table_dictionary"
        elif mode == "tables":
            metadata["scope"] = "table_catalog"
            metadata["table_count"] = len(records)
        elif isinstance(payload, dict) and payload.get("result") is not None and not isinstance(payload.get("result"), list):
            metadata["scope"] = "single"
        return records, metadata

    def _execute_table_read(self, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        if query.get("sys_id") not in (None, "") or query.get("id") not in (None, ""):
            payload = self._request_json("GET", request_spec["url"], operation="table_record", params=request_spec.get("params"))
            records = self._extract_result_records(payload)
            return records, {
                "operation": "table",
                "request_url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
                "record_count": len(records),
                "done": True,
                "pages_fetched": 1,
            }

        records: List[dict] = []
        pages_fetched = 0
        visited_urls: List[str] = []
        current_url = request_spec["url"]
        current_params = dict(request_spec.get("params") or {})
        max_pages = self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1, maximum=100)
        limit = self._coerce_int(current_params.get("sysparm_limit", self.config.get("default_limit", self.DEFAULT_LIMIT)), field="sysparm_limit", minimum=1, maximum=self.MAX_LIMIT)
        offset = self._coerce_int(current_params.get("sysparm_offset", 0), field="sysparm_offset", minimum=0)
        done = False

        while current_url and pages_fetched < max_pages:
            payload = self._request_json("GET", current_url, operation="table", params=current_params)
            page_records = self._extract_result_records(payload)
            pages_fetched += 1
            visited_urls.append(self._append_query(current_url, current_params))
            records.extend(page_records)
            if len(page_records) < limit:
                done = True
                break
            offset += limit
            current_params = dict(current_params)
            current_params["sysparm_offset"] = offset
            if len(page_records) == 0:
                done = True
                break
            if pages_fetched >= max_pages:
                done = False
                break
        metadata = {
            "operation": "table",
            "request_url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            "pages_fetched": pages_fetched,
            "record_count": len(records),
            "visited_urls": visited_urls,
            "done": done,
            "page_size": limit,
        }
        return records, metadata

    def _request_json(self, method: str, url: str, *, operation: str, params: Optional[Dict[str, Any]] = None) -> Any:
        self._ensure_connected()
        session: requests.Session = self.client["session"]

        def _call():
            response = session.request(method=method, url=url, params=params, timeout=self.timeout_seconds)
            self._raise_for_status(response, operation=operation)
            return response

        log_event(
            "info",
            "servicenow.request",
            connector=self.connector_id,
            operation=operation,
            method=method,
            url=url,
            params=params or {},
            headers=self._sanitize_headers(session.headers),
        )
        response, retry_meta = run_with_retry(
            _call,
            policy=self.retry_policy,
            retry_if=lambda exc: not isinstance(exc, RateLimitError) and is_transient_exception(exc),
        )
        try:
            payload = response.json()
        except Exception as exc:
            raise ReadError("ServiceNow response was not valid JSON", details={"status_code": response.status_code, "url": response.url}) from exc
        log_event(
            "info",
            "servicenow.response",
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
        body_error = self._extract_servicenow_error(response)
        details = {
            "operation": operation,
            "status_code": status,
            "url": getattr(response, "url", ""),
            "reason": getattr(response, "reason", ""),
            "response_preview": self._response_preview(response),
        }
        if body_error:
            details["servicenow_error"] = body_error
        if status in {401, 403}:
            raise AuthError(f"{operation} failed with HTTP {status}", details=details)
        if status == 400:
            raise ReadError(f"{operation} failed with HTTP 400", details=details)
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

    def _extract_servicenow_error(self, response: requests.Response) -> Dict[str, Any]:
        try:
            payload = response.json()
        except Exception:
            return {}
        if not isinstance(payload, dict):
            return {}
        error = payload.get("error")
        if isinstance(error, dict):
            return {
                "message": error.get("message"),
                "detail": error.get("detail"),
            }
        return {}

    def _table_url(self, table: str, sys_id: Optional[str] = None, *, allow_unconnected: bool = False) -> str:
        if not allow_unconnected:
            self._ensure_connected()
            api_base_url = self.client["api_base_url"]
        else:
            api_base_url = str((self.config or {}).get("api_base_url") or "https://example.service-now.com/api/now/table")
        base = urljoin(f"{api_base_url.rstrip('/')}/", str(table).strip().lstrip("/"))
        if sys_id not in (None, ""):
            return f"{base.rstrip('/')}/{sys_id}"
        return base

    def _resolve_read_mode(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("mode") or query.get("operation") or "").strip().lower()
        if explicit in {"table", "record", "row"}:
            return "table"
        if explicit in {"describe", "dictionary", "schema"}:
            return "describe"
        if explicit in {"tables", "metadata_tables", "list_tables"}:
            return "tables"
        if any(query.get(key) not in (None, "") for key in ("table", "object", "sys_id", "id", "query", "sysparm_query")):
            return "table"
        return "table"

    def _extract_result_records(self, payload: Any) -> List[dict]:
        if isinstance(payload, dict) and "result" in payload:
            result = payload["result"]
        else:
            result = payload
        if isinstance(result, list):
            return [item if isinstance(item, dict) else {"value": item} for item in result]
        if isinstance(result, dict):
            return [result]
        return [{"value": result}]

    def _describe_table_item(self, table_name: str, source: Dict[str, Any]) -> Dict[str, Any]:
        params = {
            "sysparm_query": f"name={table_name}^elementISNOTEMPTY",
            "sysparm_fields": ",".join(self.DEFAULT_SYS_DICTIONARY_FIELDS),
            "sysparm_limit": self._coerce_int(self.config.get("discover_dictionary_limit", 100), field="discover_dictionary_limit", minimum=1, maximum=self.MAX_LIMIT),
            "sysparm_exclude_reference_link": "true",
        }
        payload = self._request_json("GET", self._table_url("sys_dictionary"), operation="discover_dictionary", params=params)
        fields = self._extract_result_records(payload)
        return {
            "type": "table_describe",
            "source": source,
            "table": table_name,
            "field_count": len(fields),
            "fields_preview": fields[:50],
        }

    def _dry_run_records(self, query: Dict[str, Any], mode: str, request_spec: Dict[str, Any]) -> List[dict]:
        if mode == "table":
            table = query.get("table") or query.get("object") or "incident"
            sys_id = query.get("sys_id") or query.get("id")
            if sys_id:
                return [{"sys_id": sys_id, "number": "INC0001001", "short_description": f"Demo {table} record"}]
            return [{"sys_id": "demo-sys-id", "number": "INC0001001", "short_description": f"Demo {table} row"}]
        if mode == "describe":
            return [
                {"name": query.get("table") or "incident", "element": "number", "column_label": "Number", "internal_type": "string"},
                {"name": query.get("table") or "incident", "element": "short_description", "column_label": "Short description", "internal_type": "string"},
            ]
        return [
            {"name": "incident", "label": "Incident", "super_class": "task"},
            {"name": "alm_asset", "label": "Asset", "super_class": "cmdb"},
        ]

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
            "mode", "operation", "table", "object", "sys_id", "id", "fields", "query", "sysparm_query",
            "display_value", "exclude_reference_link", "limit", "offset", "params", "max_pages",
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
        if not self.connected or not isinstance(self.client, dict):
            raise ConfigError("Connector is not connected")

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, RateLimitError, PermanentConnectionError, TransientConnectionError)):
            return exc
        message = str(exc).lower()
        if any(marker in message for marker in ["401", "403", "unauthorized", "forbidden", "invalid_grant", "invalid_client"]):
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
            "headers": self._sanitize_headers((self.client or {}).get("session", {}).headers if isinstance(self.client, dict) and hasattr(self.client.get("session"), "headers") else {}),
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

    def _normalize_display_value(self, value: Any) -> str:
        normalized = str(value).strip().lower()
        if normalized in {"true", "false", "all"}:
            return normalized
        raise ConfigError("display_value/default_display_value must be one of: true, false, all")

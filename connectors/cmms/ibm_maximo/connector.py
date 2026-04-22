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
from core.retry import is_transient_exception, run_with_retry


class IbmMaximoConnector(BaseConnector):
    connector_id = "ibm_maximo"
    auth_type = "oauth2"
    category = "cmms"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_PAGE_SIZE = 100
    DEFAULT_MAX_PAGES = 10
    MAX_PAGE_SIZE = 5000
    REDACTED_HEADERS = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "apikey",
        "x-api-key",
        "maxauth",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._auth_mode: str = "maxauth"
        self._last_connect_error: Optional[Dict[str, Any]] = None
        self._last_preflight: Optional[Dict[str, Any]] = None

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self.config = {}
        self._last_connect_error = None
        self._last_preflight = None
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

            auth_payload = self._build_auth(normalized)
            session = requests.Session()
            session.headers.update({
                "Accept": "application/json, application/ld+json, text/plain;q=0.8, */*;q=0.5",
                "User-Agent": normalized["user_agent"],
                "x-public-uri": normalized["base_url"],
            })
            session.headers.update(self._coerce_mapping(normalized.get("headers"), field="headers"))
            session.verify = normalized["verify_tls"]
            if auth_payload.get("authorization_header"):
                session.headers["Authorization"] = str(auth_payload["authorization_header"])
            if auth_payload.get("maxauth_header"):
                session.headers["maxauth"] = str(auth_payload["maxauth_header"])
            if auth_payload.get("apikey_header_name"):
                session.headers[str(auth_payload["apikey_header_name"])] = str(auth_payload["apikey_header_value"])
            if auth_payload.get("cookie_header"):
                session.headers["Cookie"] = str(auth_payload["cookie_header"])
            if auth_payload.get("requests_auth"):
                session.auth = auth_payload["requests_auth"]

            family_base_url = self._family_base_url(normalized)
            os_base_url = urljoin(f"{family_base_url.rstrip('/')}/", "os/") if normalized["api_family"] in {"oslc", "api"} else None

            self.config = normalized
            self._auth_mode = auth_payload["auth_mode"]
            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "family_base_url": family_base_url,
                "os_base_url": os_base_url,
                "api_family": normalized["api_family"],
                "auth_mode": auth_payload["auth_mode"],
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            self.source(
                host=normalized["base_url"],
                source_type="cmms",
                vendor="ibm",
                extra={
                    "product": "maximo",
                    "api_family": normalized["api_family"],
                    "auth_mode": self._auth_mode,
                },
            )
            self.connected = True

            if not normalized.get("dry_run", False) and self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight"):
                self._preflight_connection()

            log_event(
                "info",
                "ibm_maximo.connect.success",
                connector=self.connector_id,
                base_url=normalized["base_url"],
                family_base_url=family_base_url,
                api_family=normalized["api_family"],
                auth_mode=self._auth_mode,
                headers=self._sanitize_headers(session.headers),
            )
            return True
        except Exception as exc:
            classified = self._classify_exception(exc)
            self._last_connect_error = self._error_payload(classified)
            log_event(
                "error",
                "ibm_maximo.connect.failed",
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
        self._last_preflight = None
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="cmms", vendor="ibm", extra={"product": "maximo"})
        try:
            effective_query = self._apply_profile(self._resolve_nested_env_values(dict(query or {})))
            mode = self._resolve_read_mode(effective_query)
            if effective_query.get("dry_run", False):
                request_spec = self._build_request_spec(effective_query, mode=mode, allow_unconnected=True)
                records = self._dry_run_records(effective_query, mode, request_spec)
                metadata = {
                    "mode": "dry_run",
                    "operation": mode,
                    "request": self._preview_request(request_spec),
                    "record_count": len(records),
                }
                if effective_query.get("profile"):
                    metadata["profile"] = effective_query["profile"]
                return self.ok(
                    source,
                    self._infer_domain(mode, effective_query, request_spec),
                    records,
                    metadata,
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective_query, mode=mode)
            records, metadata = self._execute_request(mode, request_spec, effective_query)
            if effective_query.get("profile"):
                metadata["profile"] = effective_query["profile"]
            return self.ok(source, self._infer_domain(mode, effective_query, request_spec), records, metadata, time.time() - start)
        except Exception as exc:
            classified = self._classify_exception(exc)
            error_payload = self._error_payload(classified)
            log_event(
                "error",
                "ibm_maximo.read.failed",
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
        source = self._last_source or self.source(source_type="cmms", vendor="ibm", extra={"product": "maximo"})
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
                metadata = {
                    "mode": "dry_run",
                    "api_family": self.client["api_family"],
                    "auth_mode": self._auth_mode,
                    "family_base_url": self.client["family_base_url"],
                }
                if self._last_preflight:
                    metadata["preflight"] = self._last_preflight
                return self.ok(
                    source,
                    "maintenance",
                    [{
                        "test": "configured",
                        "mode": "dry_run",
                        "auth_mode": self._auth_mode,
                        "base_url": self.client["base_url"],
                        "family_base_url": self.client["family_base_url"],
                        "api_family": self.client["api_family"],
                    }],
                    metadata,
                    time.time() - start,
                )

            if self.config.get("test_path"):
                url = self._absolute_url(str(self.config["test_path"]))
                response = self._request_response("GET", url, operation="test_path")
                payload = self._parse_json_or_text(response)
                trace = self._trace_metadata(response)
                records = [{
                    "test": "connected",
                    "api_family": self.client["api_family"],
                    "auth_mode": self._auth_mode,
                    "url": response.url,
                    "status_code": response.status_code,
                    "payload_type": type(payload).__name__,
                }]
                metadata = {
                    "request_url": response.url,
                    "status_code": response.status_code,
                    "payload_type": type(payload).__name__,
                }
                if trace:
                    metadata["trace"] = trace
                if self._last_preflight:
                    metadata["preflight"] = self._last_preflight
                return self.ok(source, "maintenance", records, metadata, time.time() - start)

            request_spec = self._build_request_spec({
                "mode": "object_structure",
                "object_structure": self.config.get("default_object_structure") or "mxapiasset",
                "page_size": 1,
                "select": self.config.get("test_select") or "href",
                "lean": True,
            }, mode="object_structure")
            records, metadata = self._execute_object_structure(request_spec, {"max_pages": 1})
            if self._last_preflight:
                metadata["preflight"] = self._last_preflight
            return self.ok(
                source,
                "maintenance",
                [{
                    "test": "connected",
                    "api_family": self.client["api_family"],
                    "auth_mode": self._auth_mode,
                    "request_url": metadata.get("request_url"),
                    "record_count": len(records),
                }],
                metadata,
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
        source = self._last_source or self.source(source_type="cmms", vendor="ibm", extra={"product": "maximo"})
        items: List[dict] = []
        profiles = sorted(self._profiles().keys())
        if profiles:
            items.append({"type": "profiles", "available_profiles": profiles, "source": source})

        capabilities = {
            "type": "capabilities",
            "source": source,
            "api_family": (self.client or {}).get("api_family") or self.config.get("api_family") or "oslc",
            "auth_mode": (self.client or {}).get("auth_mode") or self.config.get("auth_mode") or self._auth_mode,
            "default_object_structure": self.config.get("default_object_structure") or "mxapiasset",
            "supports": [
                "object_structure_reads",
                "raw_path_reads",
                "saved_query_passthrough",
                "dry_run_previews",
                "optional_nextPage_pagination",
                "discovery_via_configured_paths",
                "trace_metadata_passthrough",
                "maintenance_domain_inference",
            ],
            "notes": [
                "Maximo endpoint shapes vary by version, object structure publication and tenant configuration.",
                "Default implementation targets published REST/OSLC object structures under /maximo/oslc/os or /maximo/api/os.",
                "For tenant-specific routes, use mode=path and pass the exact relative path or absolute URL.",
                "Result metadata includes request/trace context and best-effort entity hints; it does not claim tenant field validation.",
            ],
        }
        items.append(capabilities)

        if not self.connected or not self.client:
            items.append({
                "type": "configured_defaults",
                "source": source,
                "default_object_structure": self.config.get("default_object_structure") or "mxapiasset",
                "discovery_paths": self._normalize_string_list(self.config.get("discovery_paths")),
                "discover_object_structures": self._normalize_string_list(self.config.get("discover_object_structures")),
            })
            items.append({
                "type": "limitations",
                "source": source,
                "note": "Connect first to probe remote discovery paths or sample configured object structures.",
            })
            return items

        if self.config.get("dry_run", False):
            if self._last_preflight:
                items.append({"type": "preflight", "source": source, **self._last_preflight})
            items.append({
                "type": "object_structures_preview",
                "source": source,
                "object_structures": ["mxapiasset", "mxapiwo", "mxapilocation"],
                "note": "Dry-run preview only; real published object structures depend on the Maximo tenant.",
            })
            return items

        try:
            for path in self._normalize_string_list(self.config.get("discovery_paths"))[:5]:
                url = self._absolute_url(path)
                response = self._request_response("GET", url, operation="discover_path")
                payload = self._parse_json_or_text(response)
                discovery_item = {
                    "type": "discovery_path",
                    "source": source,
                    "path": path,
                    "url": response.url,
                    "status_code": response.status_code,
                    "summary": self._payload_summary(payload),
                }
                trace = self._trace_metadata(response)
                if trace:
                    discovery_item["trace"] = trace
                items.append(discovery_item)

            for object_structure in self._normalize_string_list(self.config.get("discover_object_structures"))[:10]:
                spec = self._build_request_spec({
                    "mode": "object_structure",
                    "object_structure": object_structure,
                    "page_size": 1,
                    "lean": True,
                    "select": self.config.get("discover_select") or "href,description,status,siteid,wonum,assetnum,location",
                }, mode="object_structure")
                records, metadata = self._execute_object_structure(spec, {"max_pages": 1})
                items.append({
                    "type": "object_structure_sample",
                    "source": source,
                    "object_structure": object_structure,
                    "record_count": len(records),
                    "request_url": metadata.get("request_url"),
                    "entity_hint": self._infer_entity_hint(object_structure=object_structure),
                    "records_preview": records[:3],
                    "metadata": {
                        "response_info": metadata.get("response_info", {}),
                        "trace": metadata.get("trace", {}),
                    },
                })

            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(self._classify_exception(exc)))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        inferred_auth_mode = normalized.get("auth_mode") or normalized.get("authentication") or normalized.get("mode")
        if not inferred_auth_mode:
            if normalized.get("access_token"):
                inferred_auth_mode = "bearer"
            elif normalized.get("api_key"):
                inferred_auth_mode = "apikey"
            elif normalized.get("session_cookie") or normalized.get("cookie"):
                inferred_auth_mode = "cookie"
            else:
                inferred_auth_mode = "maxauth"
        auth_mode = str(inferred_auth_mode).strip().lower()
        aliases = {
            "bearer_token": "bearer",
            "token": "bearer",
            "oauth2": "bearer",
            "access_token": "bearer",
            "header_api_key": "apikey",
            "api_key": "apikey",
            "maximo": "maxauth",
            "basic_auth": "basic",
            "session": "cookie",
        }
        auth_mode = aliases.get(auth_mode, auth_mode)
        if auth_mode not in {"maxauth", "basic", "bearer", "apikey", "cookie", "custom_header", "none"}:
            raise ConfigError("auth_mode must be one of: maxauth, basic, bearer, apikey, cookie, custom_header, none")
        normalized["auth_mode"] = auth_mode

        base_url = str(normalized.get("base_url") or normalized.get("host") or "").strip().rstrip("/")
        if not normalized.get("dry_run", False):
            if not base_url:
                raise ConfigError("base_url is required")
            if not base_url.startswith(("https://", "http://")):
                raise ConfigError("base_url must start with https:// or http://")
        normalized["base_url"] = base_url or "https://example.maximo.local"

        api_family = str(normalized.get("api_family") or normalized.get("family") or "oslc").strip().lower()
        aliases_family = {
            "jsonapi": "api",
            "json": "api",
            "rest": "api",
            "direct": "raw",
        }
        api_family = aliases_family.get(api_family, api_family)
        if api_family not in {"oslc", "api", "raw"}:
            raise ConfigError("api_family must be one of: oslc, api, raw")
        normalized["api_family"] = api_family

        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1, maximum=300)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["connect_preflight"] = self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight")
        normalized["page_size"] = self._coerce_int(normalized.get("page_size", self.DEFAULT_PAGE_SIZE), field="page_size", minimum=1, maximum=self.MAX_PAGE_SIZE)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1, maximum=100)
        normalized["lean"] = self._coerce_bool(normalized.get("lean", True), field="lean")
        normalized["user_agent"] = str(normalized.get("user_agent") or "trim-ibm-maximo-connector/2.0")

        default_query_params = self._coerce_mapping(normalized.get("default_query_params"), field="default_query_params")
        normalized["default_query_params"] = default_query_params
        normalized["default_object_structure"] = str(normalized.get("default_object_structure") or "").strip()
        normalized["default_select"] = str(normalized.get("default_select") or "").strip()
        normalized["default_where"] = str(normalized.get("default_where") or "").strip()
        normalized["default_saved_query"] = str(normalized.get("default_saved_query") or "").strip()
        normalized["oslc_base_path"] = str(normalized.get("oslc_base_path") or "/maximo/oslc").strip()
        normalized["api_base_path"] = str(normalized.get("api_base_path") or "/maximo/api").strip()
        normalized["raw_base_path"] = str(normalized.get("raw_base_path") or "/").strip()
        normalized["test_path"] = str(normalized.get("test_path") or "").strip()
        normalized["discovery_paths"] = self._normalize_string_list(normalized.get("discovery_paths"))
        normalized["discover_object_structures"] = self._normalize_string_list(normalized.get("discover_object_structures"))

        if not normalized.get("dry_run", False):
            if auth_mode in {"maxauth", "basic"}:
                self.require(normalized, ["username", "password"])
            elif auth_mode == "bearer":
                self.require(normalized, ["access_token"])
            elif auth_mode == "apikey":
                self.require(normalized, ["api_key"])
            elif auth_mode == "cookie":
                if not any(normalized.get(key) not in (None, "") for key in ("session_cookie", "cookie", "cookies")):
                    raise ConfigError("session_cookie, cookie or cookies is required for auth_mode=cookie")
            elif auth_mode == "custom_header":
                self.require(normalized, ["auth_header_name", "auth_header_value"])

        return normalized

    def _family_base_url(self, config: Dict[str, Any]) -> str:
        if config["api_family"] == "oslc":
            return urljoin(f"{config['base_url'].rstrip('/')}/", config["oslc_base_path"].lstrip("/"))
        if config["api_family"] == "api":
            return urljoin(f"{config['base_url'].rstrip('/')}/", config["api_base_path"].lstrip("/"))
        return urljoin(f"{config['base_url'].rstrip('/')}/", config["raw_base_path"].lstrip("/"))

    def _build_auth(self, config: Dict[str, Any]) -> Dict[str, Any]:
        auth_mode = config["auth_mode"]
        payload: Dict[str, Any] = {"auth_mode": auth_mode}
        if auth_mode == "none":
            return payload
        if auth_mode == "maxauth":
            token = base64.b64encode(f"{config['username']}:{config['password']}".encode("utf-8")).decode("ascii")
            payload["maxauth_header"] = token
            return payload
        if auth_mode == "basic":
            payload["requests_auth"] = (str(config["username"]), str(config["password"]))
            return payload
        if auth_mode == "bearer":
            payload["authorization_header"] = f"Bearer {config['access_token']}"
            return payload
        if auth_mode == "apikey":
            payload["apikey_header_name"] = str(config.get("api_key_header") or "apikey")
            prefix = str(config.get("api_key_prefix") or "")
            payload["apikey_header_value"] = f"{prefix}{config['api_key']}" if prefix else str(config["api_key"])
            return payload
        if auth_mode == "cookie":
            payload["cookie_header"] = self._cookie_header(config)
            return payload
        if auth_mode == "custom_header":
            payload["apikey_header_name"] = str(config["auth_header_name"])
            payload["apikey_header_value"] = str(config["auth_header_value"])
            return payload
        raise ConfigError(f"Unsupported auth_mode: {auth_mode}")

    def _cookie_header(self, config: Dict[str, Any]) -> str:
        if config.get("session_cookie"):
            return str(config["session_cookie"])
        if config.get("cookie"):
            return str(config["cookie"])
        cookies = self._coerce_mapping(config.get("cookies"), field="cookies")
        if cookies:
            return "; ".join(f"{k}={v}" for k, v in cookies.items())
        raise ConfigError("cookie configuration is empty")

    def _preflight_connection(self) -> None:
        path = self.config.get("test_path") or (self.client["family_base_url"] if self.client else self.config["base_url"])
        url = self._absolute_url(str(path))
        response = self._request_response("GET", url, operation="connect_preflight")
        self._last_preflight = {
            "path": str(path),
            "request_url": response.url,
            "status_code": response.status_code,
            "at": self.now_iso(),
        }
        trace = self._trace_metadata(response)
        if trace:
            self._last_preflight["trace"] = trace

    def _resolve_read_mode(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("mode") or query.get("operation") or "").strip().lower()
        if explicit in {"object_structure", "os", "collection", "saved_query"}:
            return "object_structure"
        if explicit in {"path", "raw", "resource_path", "endpoint"}:
            return "path"
        if query.get("path") not in (None, ""):
            return "path"
        return "object_structure"

    def _build_request_spec(self, query: Dict[str, Any], *, mode: str, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()

        if mode == "path":
            path = query.get("path") or query.get("endpoint") or "/"
            if not isinstance(path, str):
                raise ConfigError("path must be a string")
            params = self._coerce_mapping(query.get("params"), field="params")
            params = {**self.config.get("default_query_params", {}), **params}
            return {
                "mode": mode,
                "method": str(query.get("method") or "GET").upper(),
                "url": self._absolute_url(path),
                "params": params,
            }

        object_structure = str(query.get("object_structure") or query.get("object") or self.config.get("default_object_structure") or "").strip()
        if not object_structure:
            raise ConfigError("object_structure is required for object_structure mode")
        if self.config.get("api_family") == "raw":
            raise ConfigError("object_structure mode requires api_family oslc or api")

        path_suffix = str(query.get("path_suffix") or query.get("resource_path") or "").strip()
        base = urljoin(f"{self.client['os_base_url'].rstrip('/')}/", object_structure.lstrip("/")) if self.client else object_structure
        url = urljoin(f"{base.rstrip('/')}/", path_suffix.lstrip("/")) if path_suffix else base
        params = dict(self.config.get("default_query_params", {}))
        params.update(self._coerce_mapping(query.get("params"), field="params"))

        select_value = str(query.get("select") or self.config.get("default_select") or "").strip()
        where_value = str(query.get("where") or self.config.get("default_where") or "").strip()
        saved_query = str(query.get("saved_query") or self.config.get("default_saved_query") or "").strip()
        page_size = self._coerce_int(query.get("page_size", self.config.get("page_size", self.DEFAULT_PAGE_SIZE)), field="page_size", minimum=1, maximum=self.MAX_PAGE_SIZE)
        lean = self._coerce_bool(query.get("lean", self.config.get("lean", True)), field="lean")
        page_number = query.get("page") or query.get("pageno")
        if page_number not in (None, ""):
            params["pageno"] = self._coerce_int(page_number, field="pageno", minimum=1)
        params.setdefault("lean", 1 if lean else 0)
        params.setdefault("oslc.pageSize", page_size)
        if select_value:
            params.setdefault("oslc.select", select_value)
        if where_value:
            params.setdefault("oslc.where", where_value)
        if saved_query:
            params.setdefault("savedQuery", saved_query)
        if query.get("collection_count") is not None:
            params["collectioncount"] = 1 if self._coerce_bool(query.get("collection_count"), field="collection_count") else 0

        return {
            "mode": mode,
            "method": "GET",
            "url": url,
            "params": params,
            "object_structure": object_structure,
            "page_size": page_size,
        }

    def _execute_request(self, mode: str, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        if mode == "path":
            response = self._request_response(request_spec["method"], request_spec["url"], operation="path", params=request_spec.get("params"))
            payload = self._parse_json_or_text(response)
            records = self._records_from_payload(payload)
            metadata = {
                "operation": "path",
                "request_url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
                "resolved_url": response.url,
                "status_code": response.status_code,
                "payload_type": type(payload).__name__,
                "record_count": len(records),
                "entity_hint": self._infer_entity_hint(path=request_spec.get("url")),
            }
            trace = self._trace_metadata(response)
            if trace:
                metadata["trace"] = trace
            return records, metadata
        return self._execute_object_structure(request_spec, query)

    def _execute_object_structure(self, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        pages_fetched = 0
        visited_urls: List[str] = []
        current_url = request_spec["url"]
        current_params = dict(request_spec.get("params") or {})
        max_pages = self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1, maximum=100)
        response_info: Dict[str, Any] = {}

        while current_url and pages_fetched < max_pages:
            response = self._request_response("GET", current_url, operation="object_structure", params=current_params)
            payload = self._parse_json_or_text(response)
            page_records = self._records_from_payload(payload)
            records.extend(page_records)
            pages_fetched += 1
            visited_urls.append(self._append_query(current_url, current_params))
            response_info = self._response_info(payload)
            next_page = self._next_page_url(payload, response)
            if next_page:
                current_url = next_page
                current_params = {}
                continue
            if len(page_records) < int(request_spec.get("page_size", self.DEFAULT_PAGE_SIZE)):
                break
            if current_params.get("pageno"):
                current_params = dict(current_params)
                current_params["pageno"] = int(current_params.get("pageno", 1)) + 1
            else:
                break

        metadata = {
            "operation": "object_structure",
            "object_structure": request_spec.get("object_structure"),
            "entity_hint": self._infer_entity_hint(object_structure=request_spec.get("object_structure")),
            "request_url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            "pages_fetched": pages_fetched,
            "record_count": len(records),
            "visited_urls": visited_urls,
            "response_info": response_info,
            "identifier_fields": self._identifier_fields(records),
        }
        if response_info:
            metadata["has_next_page_hint"] = bool(self._next_page_value(response_info))
        trace = self._trace_metadata(response)
        if trace:
            metadata["trace"] = trace
        return records, metadata

    def _request_response(self, method: str, url: str, *, operation: str, params: Optional[Dict[str, Any]] = None) -> requests.Response:
        self._ensure_connected()
        session: requests.Session = self.client["session"]

        def _call():
            response = session.request(method=method, url=url, params=params, timeout=self.timeout_seconds)
            self._raise_for_status(response, operation=operation)
            return response

        log_event(
            "info",
            "ibm_maximo.request",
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
        log_event(
            "info",
            "ibm_maximo.response",
            connector=self.connector_id,
            operation=operation,
            url=response.url,
            status_code=response.status_code,
            retry=retry_meta,
        )
        return response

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

    def _parse_json_or_text(self, response: requests.Response) -> Any:
        content_type = ((getattr(response, "headers", {}) or {}).get("Content-Type", "") or "").lower()
        text = getattr(response, "text", "") or ""
        if "json" in content_type or text.strip().startswith(("{", "[")):
            try:
                return response.json()
            except Exception as exc:
                raise ReadError("Maximo response was not valid JSON", details={"url": response.url, "content_type": content_type}) from exc
        return {"text": text, "content_type": content_type or "text/plain"}

    def _records_from_payload(self, payload: Any) -> List[dict]:
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            for key in ("member", "rdfs:member", "spi:member", "items", "data", "value", "result"):
                if isinstance(payload.get(key), list):
                    return [item if isinstance(item, dict) else {"value": item} for item in payload[key]]
            return [payload]
        return [{"value": payload}]

    def _response_info(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        for key in ("responseInfo", "responseinfo", "oslc:ResponseInfo", "spi:responseInfo"):
            value = payload.get(key)
            if isinstance(value, dict):
                return value
        return {}

    def _next_page_url(self, payload: Any, response: requests.Response) -> Optional[str]:
        response_info = self._response_info(payload)
        next_value = self._next_page_value(response_info)
        if isinstance(next_value, str) and next_value.strip():
            return self._absolute_url(next_value)
        if isinstance(next_value, dict):
            href = next_value.get("href") or next_value.get("rdf:resource") or next_value.get("resource")
            if href:
                return self._absolute_url(str(href))
        if isinstance(payload, dict):
            direct_next = payload.get("next")
            if isinstance(direct_next, str) and direct_next.strip():
                return self._absolute_url(direct_next)
        link_header = (getattr(response, "headers", {}) or {}).get("Link")
        if link_header:
            for part in link_header.split(","):
                section = part.strip()
                if 'rel="next"' in section and section.startswith("<"):
                    return self._absolute_url(section[1:].split(">", 1)[0])
        return None

    def _next_page_value(self, response_info: Dict[str, Any]) -> Any:
        for key in ("nextPage", "nextpage", "oslc:nextPage"):
            value = response_info.get(key)
            if value not in (None, ""):
                return value
        return None

    def _payload_summary(self, payload: Any) -> Dict[str, Any]:
        if isinstance(payload, dict):
            return {
                "payload_type": "dict",
                "keys": sorted(list(payload.keys()))[:20],
                "record_count_preview": len(self._records_from_payload(payload)),
            }
        if isinstance(payload, list):
            return {"payload_type": "list", "length": len(payload)}
        return {"payload_type": type(payload).__name__}

    def _infer_domain(self, mode: str, query: Dict[str, Any], request_spec: Dict[str, Any]) -> str:
        explicit_domain = str(query.get("domain") or "").strip().lower()
        if explicit_domain in {"production", "maintenance", "energy", "quality", "raw"}:
            return explicit_domain
        entity_hint = self._infer_entity_hint(
            object_structure=request_spec.get("object_structure") or query.get("object_structure") or query.get("object"),
            path=request_spec.get("url") or query.get("path") or query.get("endpoint"),
        )
        if entity_hint in {"asset", "work_order", "location", "service_request", "job_plan", "preventive_maintenance"}:
            return "maintenance"
        if mode == "object_structure":
            return "maintenance"
        return "raw"

    def _infer_entity_hint(self, *, object_structure: Any = None, path: Any = None) -> str:
        haystack = " ".join(str(part or "") for part in (object_structure, path)).lower()
        if any(token in haystack for token in ("mxapiasset", "/asset", "assetnum", "asset/")):
            return "asset"
        if any(token in haystack for token in ("mxapiwo", "workorder", "work_order", "wonum", "/wo", "/workorder")):
            return "work_order"
        if any(token in haystack for token in ("mxapilocation", "/location", "location/")):
            return "location"
        if any(token in haystack for token in ("mxapisr", "servicerequest", "service_request", "/sr")):
            return "service_request"
        if any(token in haystack for token in ("jobplan", "mxapijobplan")):
            return "job_plan"
        if any(token in haystack for token in ("preventivemaintenance", "pm/", "mxapipm")):
            return "preventive_maintenance"
        return "unknown"

    def _identifier_fields(self, records: List[dict]) -> List[str]:
        preferred = ["assetnum", "wonum", "location", "ticketid", "siteid", "href", "spi:href", "rdf:about", "id"]
        fields: List[str] = []
        for record in records[:10]:
            if not isinstance(record, dict):
                continue
            for key in preferred:
                if key in record and key not in fields:
                    fields.append(key)
        return fields

    def _trace_metadata(self, response: requests.Response) -> Dict[str, Any]:
        headers = getattr(response, "headers", {}) or {}
        trace: Dict[str, Any] = {}
        for header_name in (
            "x-request-id",
            "x-correlation-id",
            "x-global-transaction-id",
            "x-mx-transaction-id",
            "traceparent",
            "tracestate",
        ):
            value = headers.get(header_name) or headers.get(header_name.title()) or headers.get(header_name.upper())
            if value not in (None, ""):
                trace[header_name] = value
        return trace

    def _dry_run_records(self, query: Dict[str, Any], mode: str, request_spec: Dict[str, Any]) -> List[dict]:
        if mode == "path":
            return [{
                "_preview": True,
                "method": request_spec["method"],
                "url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            }]
        object_structure = request_spec.get("object_structure") or query.get("object_structure") or "mxapiasset"
        if object_structure.lower() == "mxapiwo":
            return [{"wonum": "WO1001", "description": "Dry-run Maximo work order", "status": "WAPPR"}]
        if object_structure.lower() == "mxapilocation":
            return [{"location": "LOC-100", "description": "Dry-run location", "siteid": "BEDFORD"}]
        return [{"assetnum": "ASSET-100", "description": "Dry-run Maximo asset", "status": "OPERATING"}]

    def _ensure_connected(self) -> None:
        if not self.connected or not isinstance(self.client, dict):
            raise ConfigError("Connector is not connected")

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
            "mode", "operation", "object_structure", "object", "path", "endpoint", "params",
            "select", "where", "saved_query", "page_size", "page", "pageno", "max_pages",
            "lean", "collection_count", "path_suffix", "resource_path", "method",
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

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, RateLimitError, PermanentConnectionError, TransientConnectionError)):
            return exc
        message = str(exc).lower()
        if any(marker in message for marker in ["401", "403", "unauthorized", "forbidden", "invalid token", "invalid_grant"]):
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

    def _absolute_url(self, path: str) -> str:
        if path.startswith(("https://", "http://")):
            return path
        base = self.client["base_url"] if isinstance(self.client, dict) else self.config.get("base_url", "")
        return urljoin(f"{base.rstrip('/')}/", path.lstrip("/"))

    def _sanitize_headers(self, headers: Any) -> Dict[str, Any]:
        sanitized: Dict[str, Any] = {}
        for key, value in dict(headers or {}).items():
            lowered = str(key).lower()
            if lowered in self.REDACTED_HEADERS or any(marker in lowered for marker in ("token", "secret", "password", "authorization", "cookie", "key", "maxauth")):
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
        if any(marker in lowered for marker in ("token", "secret", "password", "authorization", "cookie", "key", "maxauth")):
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

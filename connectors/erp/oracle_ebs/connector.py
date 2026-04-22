from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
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


class OracleEBSConnector(BaseConnector):
    connector_id = "oracle_ebs"
    auth_type = "credentials"
    category = "erp"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_LIMIT = 100
    DEFAULT_MAX_PAGES = 5
    MAX_LIMIT = 1000
    REDACTED_KEYS = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "icx_ticket",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.auth_mode: str = "basic"
        self.primary_mode: str = "rest"
        self._driver_name: str = "requests"

    def connect(self, config: dict) -> bool:
        try:
            resolved = self._resolve_nested_env_values(dict(config or {}))
            normalized = self._normalize_config(resolved)
            session = requests.Session()
            session.verify = normalized["verify_tls"]
            session.headers.update(
                {
                    "Accept": str(normalized.get("accept") or "application/json, application/xml, text/xml;q=0.9, */*;q=0.8"),
                    "User-Agent": str(normalized.get("user_agent") or "trim-connectors-oracle-ebs/1.0"),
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

            session_info = self._apply_auth(session, normalized)
            self.config = normalized
            self.auth_mode = normalized["auth_mode"]
            self.primary_mode = normalized["primary_mode"]
            self.client = {
                "base_url": normalized["base_url"],
                "session": session,
                "profiles": self._validate_profiles(normalized.get("profiles")),
                "default_params": self._coerce_mapping(normalized.get("default_params"), field="default_params"),
                "session_info": session_info,
            }
            self.source(
                host=normalized["base_url"],
                source_type="erp",
                vendor="oracle_ebs",
                extra={
                    "service": "integrated_soa_gateway",
                    "auth_mode": normalized["auth_mode"],
                    "primary_mode": normalized["primary_mode"],
                    "rest_base_path": normalized.get("rest_base_path"),
                    "soap_base_path": normalized.get("soap_base_path"),
                },
            )
            log_event(
                "info",
                "oracle_ebs.connect.success",
                connector=self.connector_id,
                base_url=normalized["base_url"],
                auth_mode=normalized["auth_mode"],
                primary_mode=normalized["primary_mode"],
                driver=self._driver_name,
                verify_tls=session.verify,
                headers=self._sanitize_headers(session.headers),
                session_info=self._sanitize_for_log(session_info),
            )
            self.connected = True
            return True
        except Exception as exc:
            log_event(
                "error",
                "oracle_ebs.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(self._resolve_nested_env_values(dict(config or {}))),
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
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="oracle_ebs")
        try:
            effective_query = self._apply_profile(self._resolve_nested_env_values(dict(query or {})))
            if effective_query.get("dry_run", False):
                request_spec = self._build_request_spec(effective_query, allow_unconnected=True)
                records = [{
                    "mode": request_spec["mode"],
                    "method": request_spec["method"],
                    "url": request_spec["url"],
                    "result": "ok",
                }]
                return self.ok(
                    source,
                    "raw",
                    records,
                    {"mode": "dry_run", "request": self._public_request_spec(request_spec)},
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective_query)
            if request_spec["mode"] == "soap":
                payload = self._execute_soap_request(request_spec)
            else:
                payload = self._execute_rest_request(request_spec)
            if effective_query.get("profile"):
                payload["metadata"]["profile"] = effective_query["profile"]
            return self.ok(source, "raw", payload["records"], payload["metadata"], time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "oracle_ebs.read.failed",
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
        source = self._last_source or self.source(source_type="erp", vendor="oracle_ebs")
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
                        "primary_mode": self.primary_mode,
                        "test_path": self.config.get("test_path") or self.config.get("healthcheck_path") or self.config.get("wsdl_path") or "/",
                    }],
                    {"mode": "dry_run", "service": "integrated_soa_gateway"},
                    time.time() - start,
                )
            test_mode = str(self.config.get("test_mode") or self.primary_mode).lower()
            if test_mode == "soap":
                request_spec = self._build_soap_request_spec({
                    "path": self.config.get("test_path") or self.config.get("wsdl_path") or self.config.get("soap_base_path"),
                    "method": self.config.get("test_method", "POST"),
                    "soap_action": self.config.get("test_soap_action"),
                    "soap_operation": self.config.get("test_soap_operation"),
                    "soap_body": self.config.get("test_soap_body") or self.config.get("soap_body"),
                    "response_mode": self.config.get("test_response_mode", "xml"),
                })
                payload = self._execute_soap_request(request_spec)
            else:
                request_spec = self._build_rest_request_spec({
                    "path": self.config.get("test_path") or self.config.get("healthcheck_path") or self.config.get("rest_base_path") or "/",
                    "method": self.config.get("test_method", "GET"),
                    "params": self.config.get("test_params"),
                    "response_mode": self.config.get("test_response_mode", "auto"),
                    "record_path": self.config.get("test_record_path"),
                    "max_pages": 1,
                })
                payload = self._execute_rest_request(request_spec)
            record = {
                "test": "connected",
                "auth_mode": self.auth_mode,
                "primary_mode": test_mode,
                "path": request_spec.get("path") or request_spec.get("url"),
            }
            if payload["metadata"].get("status_code") is not None:
                record["status_code"] = payload["metadata"]["status_code"]
            if payload["records"]:
                record["sample"] = payload["records"][0]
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
        source = self._last_source or self.source(source_type="erp", vendor="oracle_ebs")
        try:
            items: List[dict] = []
            profiles = sorted(self._profiles().keys())
            if profiles:
                items.append({
                    "type": "profiles",
                    "available_profiles": profiles,
                    "source": source,
                })

            if not self.connected or not self.client:
                return items or [{"hint": "Connect first to inspect configured REST metadata or WSDL endpoints."}]

            discover_rest_paths = self._coerce_list(self.config.get("discover_rest_paths"), field="discover_rest_paths")
            for path in discover_rest_paths:
                spec = self._build_rest_request_spec({
                    "path": path,
                    "method": "GET",
                    "response_mode": "auto",
                    "max_pages": 1,
                })
                payload = self._execute_rest_request(spec)
                items.append({
                    "type": "rest_endpoint",
                    "path": path,
                    "status_code": payload["metadata"].get("status_code"),
                    "record_count_preview": len(payload["records"]),
                    "records_preview": payload["records"][:10],
                    "source": source,
                })

            wsdl_path = self.config.get("wsdl_path")
            if wsdl_path not in (None, ""):
                spec = self._build_rest_request_spec({
                    "path": wsdl_path,
                    "method": "GET",
                    "response_mode": "text",
                    "max_pages": 1,
                })
                payload = self._execute_rest_request(spec)
                wsdl_text = payload["records"][0].get("content", "") if payload["records"] else ""
                items.append({
                    "type": "wsdl",
                    "path": wsdl_path,
                    "status_code": payload["metadata"].get("status_code"),
                    "service_count": wsdl_text.count("<wsdl:service") + wsdl_text.count("<service"),
                    "port_type_count": wsdl_text.count("<wsdl:portType") + wsdl_text.count("<portType"),
                    "operation_count": wsdl_text.count("<wsdl:operation") + wsdl_text.count("<operation"),
                    "preview": wsdl_text[:1000],
                    "source": source,
                })

            if not items:
                items.append({
                    "hint": "Configure discover_rest_paths and/or wsdl_path to inspect deployed Oracle EBS interfaces.",
                    "source": source,
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        base_url = str(normalized.get("base_url") or normalized.get("host") or "").strip().rstrip("/")
        if not base_url:
            raise ConfigError("base_url or host is required")
        if not base_url.startswith(("https://", "http://")):
            raise ConfigError("base_url must start with http:// or https://")

        auth_mode = self._normalize_auth_mode(normalized.get("auth_mode") or normalized.get("authentication") or "basic")
        primary_mode = str(normalized.get("primary_mode") or normalized.get("mode") or "rest").strip().lower()
        if primary_mode not in {"rest", "soap"}:
            raise ConfigError("primary_mode must be 'rest' or 'soap'")

        normalized["base_url"] = base_url
        normalized["auth_mode"] = auth_mode
        normalized["primary_mode"] = primary_mode
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["rest_base_path"] = self._normalize_path(normalized.get("rest_base_path") or "/webservices/rest")
        normalized["soap_base_path"] = self._normalize_path(normalized.get("soap_base_path") or "/webservices/SOAProvider/plsql")
        normalized["wsdl_path"] = self._normalize_optional_path(normalized.get("wsdl_path"))
        normalized["healthcheck_path"] = self._normalize_optional_path(normalized.get("healthcheck_path"))
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1)
        normalized["pagination"] = self._normalize_pagination(normalized.get("pagination"))
        return normalized

    def _apply_auth(self, session: requests.Session, config: Dict[str, Any]) -> Dict[str, Any]:
        if config["auth_mode"] == "none":
            return {"mode": "none"}
        if config["auth_mode"] == "basic":
            username = config.get("username") or config.get("user")
            password = config.get("password") or config.get("passwd")
            if username in (None, "") or password in (None, ""):
                raise AuthError("username/user and password/passwd are required for auth_mode=basic")
            session.auth = (str(username), str(password))
            return {"mode": "basic", "username": str(username)}
        if config["auth_mode"] in {"bearer", "token"}:
            token = config.get("access_token") or config.get("token")
            if not token:
                raise AuthError("access_token or token is required for bearer auth")
            session.headers["Authorization"] = f"Bearer {token}"
            return {"mode": "bearer"}
        if config["auth_mode"] == "custom_header":
            header_name = config.get("auth_header_name")
            header_value = config.get("auth_header_value")
            if not header_name or header_value in (None, ""):
                raise AuthError("auth_header_name and auth_header_value are required for custom_header auth")
            session.headers[str(header_name)] = str(header_value)
            return {"mode": "custom_header", "header_name": str(header_name)}
        raise ConfigError(f"Unsupported auth_mode: {config['auth_mode']}")

    def _build_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        mode = self._resolve_mode(query)
        if mode == "soap":
            return self._build_soap_request_spec(query, allow_unconnected=allow_unconnected)
        return self._build_rest_request_spec(query, allow_unconnected=allow_unconnected)

    def _build_rest_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        base_headers = dict(self.client["session"].headers) if isinstance(self.client, dict) else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))

        path = self._resolve_rest_path(query)
        url = self._build_url(path)
        params = dict(self.client.get("default_params", {})) if isinstance(self.client, dict) else {}
        params.update(self._coerce_mapping(query.get("params"), field="query.params"))
        if query.get("limit") not in (None, ""):
            params["limit"] = self._coerce_int(query.get("limit"), field="limit", minimum=1, maximum=self.MAX_LIMIT)
        elif (
            "limit" not in params
            and query.get("id") in (None, "")
            and query.get("record_id") in (None, "")
            and self._coerce_bool(query.get("apply_default_limit", self.config.get("apply_default_limit", False)), field="apply_default_limit")
        ):
            params["limit"] = self._coerce_int(self.config.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        if query.get("offset") not in (None, ""):
            params["offset"] = self._coerce_int(query.get("offset"), field="offset", minimum=0)

        method = str(query.get("method") or ("GET" if not query.get("body") and not query.get("json") else "POST")).upper()
        json_body = query.get("json")
        if isinstance(json_body, str):
            try:
                json_body = json.loads(json_body)
            except json.JSONDecodeError:
                pass
        body = query.get("body")
        if body is not None and json_body is not None:
            raise ConfigError("Use only one request body mode: json or body")
        if json_body is not None:
            headers.setdefault("Content-Type", "application/json")
        timeout = self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001)
        response_mode = str(query.get("response_mode", self.config.get("response_mode", "auto"))).lower()
        if response_mode not in {"json", "xml", "text", "binary", "auto"}:
            raise ConfigError("response_mode must be one of: auto, json, xml, text, binary")
        max_pages = self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1)
        return {
            "mode": "rest",
            "path": path,
            "method": method,
            "url": url,
            "params": params,
            "headers": headers,
            "json": json_body,
            "data": body,
            "timeout": timeout,
            "response_mode": response_mode,
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 20000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": max_pages,
            "pagination": self._merge_pagination(query),
        }

    def _build_soap_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        base_headers = dict(self.client["session"].headers) if isinstance(self.client, dict) else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))
        path = self._resolve_soap_path(query)
        url = self._build_url(path)
        timeout = self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001)
        response_mode = str(query.get("response_mode", self.config.get("soap_response_mode", "xml"))).lower()
        if response_mode not in {"xml", "text", "binary", "auto"}:
            raise ConfigError("SOAP response_mode must be one of: auto, xml, text, binary")
        soap_action = query.get("soap_action") or query.get("action") or self.config.get("soap_action")
        envelope = self._build_soap_envelope(query)
        content_type = str(query.get("content_type") or self.config.get("soap_content_type") or "text/xml; charset=utf-8")
        headers.setdefault("Content-Type", content_type)
        if soap_action not in (None, ""):
            headers.setdefault("SOAPAction", str(soap_action))
        return {
            "mode": "soap",
            "path": path,
            "method": str(query.get("method") or "POST").upper(),
            "url": url,
            "params": self._coerce_mapping(query.get("params"), field="query.params"),
            "headers": headers,
            "data": envelope,
            "timeout": timeout,
            "response_mode": response_mode,
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 20000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "soap_action": soap_action,
        }

    def _execute_rest_request(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        records: List[dict] = []
        page_summaries: List[dict] = []
        pages_fetched = 0
        next_request: Optional[Dict[str, Any]] = dict(request_spec)
        max_pages = int(request_spec.get("max_pages", 1))
        last_payload_metadata: Dict[str, Any] = {}

        while next_request and pages_fetched < max_pages:
            response = self._request_once(next_request)
            payload = self._normalize_rest_response(response, next_request)
            last_payload_metadata = dict(payload.get("metadata") or {})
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
            next_request = self._next_rest_request(next_request, payload)

        metadata = {
            "mode": "rest",
            "method": request_spec["method"],
            "url": request_spec["url"],
            "pages_fetched": pages_fetched,
            "page_summaries": page_summaries,
            "pagination": request_spec.get("pagination", {}),
            **last_payload_metadata,
        }
        if page_summaries:
            metadata["status_code"] = page_summaries[-1]["status_code"]
        return {"records": records, "metadata": metadata}

    def _execute_soap_request(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        response = self._request_once(request_spec)
        payload = self._normalize_soap_response(response, request_spec)
        metadata = dict(payload["metadata"])
        metadata.update({
            "mode": "soap",
            "method": request_spec["method"],
            "url": request_spec["url"],
        })
        return {"records": payload["records"], "metadata": metadata}

    def _next_rest_request(self, current_request: Dict[str, Any], payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        pagination = current_request.get("pagination", {})
        strategy = str(pagination.get("strategy", "none")).lower()
        metadata = payload.get("metadata", {})
        if strategy == "none":
            return None
        if strategy == "next_link":
            next_link = metadata.get("next_link")
            if not next_link:
                return None
            next_request = dict(current_request)
            next_request["url"] = self._build_url(str(next_link)) if not str(next_link).startswith(("http://", "https://")) else str(next_link)
            next_request["params"] = None
            return next_request
        if strategy == "offset_limit":
            if not metadata.get("has_more"):
                return None
            params = dict(current_request.get("params") or {})
            limit = int(params.get("limit") or self.DEFAULT_LIMIT)
            offset = int(params.get("offset") or 0)
            next_request = dict(current_request)
            params["offset"] = offset + limit
            next_request["params"] = params
            return next_request
        raise ConfigError("pagination.strategy must be 'none', 'next_link', or 'offset_limit'")

    def _request_once(self, request_spec: Dict[str, Any]) -> requests.Response:
        session: requests.Session = self.client["session"]
        method = request_spec["method"]
        url = self._append_query(request_spec["url"], request_spec.get("params") or {})
        body = request_spec.get("data")
        if body is None and request_spec.get("json") is not None:
            body = json.dumps(request_spec.get("json"))

        def _do_request():
            response = session.request(
                method,
                url,
                headers=request_spec.get("headers"),
                data=body,
                timeout=request_spec["timeout"],
            )
            self._raise_for_status(response, method, url)
            return response

        log_event(
            "info",
            "oracle_ebs.request",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=url,
            headers=self._sanitize_headers(request_spec.get("headers")),
        )
        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "oracle_ebs.response",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=response.url,
            status_code=response.status_code,
            elapsed_seconds=meta["elapsed_seconds"],
            attempts=meta["attempts"],
        )
        return response

    def _raise_for_status(self, response: requests.Response, method: str, url: str) -> None:
        status = response.status_code
        if 200 <= status < 400:
            return
        details = {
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

    def _normalize_rest_response(self, response: requests.Response, request_spec: Dict[str, Any]) -> Dict[str, Any]:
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
            }
        if response_mode == "binary":
            raw = response.content or b""
            return {
                "records": [{
                    "type": "binary",
                    "encoding": "base64",
                    "content": self._base64(raw),
                    "size_bytes": len(raw),
                    "preview_hex": raw[: request_spec["binary_preview_bytes"]].hex(),
                    "content_type": content_type or "application/octet-stream",
                }],
                "metadata": metadata,
                "content_type": content_type,
            }
        if response_mode == "auto":
            if self._looks_like_json(content_type, response.text):
                return self._normalize_rest_response(response, {**request_spec, "response_mode": "json"})
            if self._looks_like_xml(content_type, response.text):
                return self._normalize_rest_response(response, {**request_spec, "response_mode": "xml"})
            return self._normalize_rest_response(response, {**request_spec, "response_mode": "text"})
        if response_mode == "xml":
            return self._normalize_xml_response(response, metadata)
        try:
            body = response.json()
        except Exception as exc:
            raise ReadError("Response was expected to be JSON but could not be parsed", details={"url": response.url, "content_type": content_type}) from exc
        records = self._extract_records(body, request_spec.get("record_path"))
        metadata.update(self._extract_rest_metadata(body))
        return {"records": records, "metadata": metadata, "content_type": content_type}

    def _normalize_soap_response(self, response: requests.Response, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        response_mode = request_spec.get("response_mode", "xml")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        metadata: Dict[str, Any] = {
            "content_type": content_type or None,
            "status_code": response.status_code,
            "url": response.url,
        }
        if request_spec.get("include_response_headers"):
            metadata["response_headers"] = dict(response.headers)
        if response_mode == "binary":
            raw = response.content or b""
            return {
                "records": [{
                    "type": "binary",
                    "encoding": "base64",
                    "content": self._base64(raw),
                    "size_bytes": len(raw),
                    "preview_hex": raw[: request_spec["binary_preview_bytes"]].hex(),
                    "content_type": content_type or "application/octet-stream",
                }],
                "metadata": metadata,
            }
        if response_mode == "text":
            text = response.text
            truncated = len(text) > request_spec["text_truncate_at"]
            if truncated:
                text = text[: request_spec["text_truncate_at"]]
            return {
                "records": [{"type": "text", "content": text, "truncated": truncated, "content_type": content_type or "text/xml"}],
                "metadata": metadata,
            }

        parsed = self._parse_xml_response(response, metadata, error_label="SOAP response could not be parsed as XML")
        root = parsed["root"]
        metadata = parsed["metadata"]
        fault = self._find_soap_fault(root)
        if fault is not None:
            raise ReadError("SOAP Fault returned by remote service", details={"fault": fault, "url": response.url, "status_code": response.status_code})
        body = self._soap_body_element(root)
        records: List[dict] = []
        if body is not None:
            for child in list(body):
                records.append(self._xml_to_value(child))
        if not records:
            records.append({"type": "xml", "root": self._strip_ns(root.tag), "text": (root.text or "").strip()})
        metadata["soap_root"] = self._strip_ns(root.tag)
        metadata["record_count"] = len(records)
        return {"records": records, "metadata": metadata}

    def _normalize_xml_response(self, response: requests.Response, metadata: Dict[str, Any]) -> Dict[str, Any]:
        parsed = self._parse_xml_response(response, metadata, error_label="REST XML response could not be parsed")
        root = parsed["root"]
        xml_metadata = parsed["metadata"]
        records: List[dict] = []
        children = list(root)
        if children:
            for child in children:
                records.append(self._xml_to_value(child))
        else:
            records.append(self._xml_to_value(root))
        xml_metadata["xml_root"] = self._strip_ns(root.tag)
        xml_metadata["record_count"] = len(records)
        return {"records": records, "metadata": xml_metadata, "content_type": xml_metadata.get("content_type")}

    def _parse_xml_response(self, response: requests.Response, metadata: Dict[str, Any], *, error_label: str) -> Dict[str, Any]:
        text = response.text
        try:
            root = ET.fromstring(text)
        except Exception as exc:
            raise ReadError(error_label, details={"url": response.url, "content_type": metadata.get("content_type")}) from exc
        return {"root": root, "metadata": dict(metadata)}

    def _extract_records(self, body: Any, record_path: Optional[str]) -> List[dict]:
        payload = body
        if record_path:
            payload = self._extract_path(body, str(record_path))
        elif isinstance(body, dict):
            if isinstance(body.get("items"), list):
                payload = body["items"]
            elif isinstance(body.get("value"), list):
                payload = body["value"]
            elif isinstance(body.get("results"), list):
                payload = body["results"]
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _extract_rest_metadata(self, body: Any) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(body, dict):
            for key in ["count", "offset", "limit", "hasMore", "has_more", "next", "nextLink"]:
                if key in body:
                    metadata[self._snake_case(key)] = body[key]
            if isinstance(body.get("links"), list):
                metadata["links"] = body["links"]
                next_link = self._link_href(body["links"], "next")
                if next_link:
                    metadata["next_link"] = next_link
            if "next" in body and isinstance(body["next"], str):
                metadata["next_link"] = body["next"]
            has_more = metadata.get("has_more")
            if has_more is None and metadata.get("next_link"):
                metadata["has_more"] = True
        return metadata

    def _resolve_mode(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("mode") or query.get("operation") or "").strip().lower()
        if explicit in {"soap", "wsdl"}:
            return "soap"
        if explicit in {"rest", "http", "json"}:
            return "rest"
        if query.get("soap_action") or query.get("soap_operation") or query.get("soap_body") or query.get("envelope"):
            return "soap"
        return self.primary_mode

    def _resolve_rest_path(self, query: Dict[str, Any]) -> str:
        if query.get("path"):
            return str(query["path"])
        if query.get("endpoint"):
            return str(query["endpoint"])
        interface = query.get("interface") or query.get("service")
        resource = query.get("resource") or query.get("resource_path")
        if interface:
            path = f"{self.config.get('rest_base_path', '/webservices/rest').rstrip('/')}/{str(interface).strip('/')}"
            if resource not in (None, ""):
                path = f"{path}/{str(resource).strip('/')}"
            record_id = query.get("record_id") or query.get("id") or query.get("key")
            if record_id not in (None, ""):
                path = f"{path}/{record_id}"
            return path
        return str(self.config.get("rest_base_path") or "/webservices/rest")

    def _resolve_soap_path(self, query: Dict[str, Any]) -> str:
        if query.get("path"):
            return str(query["path"])
        if query.get("endpoint"):
            return str(query["endpoint"])
        service = query.get("service") or query.get("interface")
        path = str(self.config.get("soap_base_path") or "/webservices/SOAProvider/plsql")
        if service not in (None, ""):
            path = f"{path.rstrip('/')}/{str(service).strip('/')}"
        return path

    def _build_url(self, path: str) -> str:
        if str(path).startswith(("http://", "https://")):
            return str(path)
        return urljoin(f"{self.config['base_url'].rstrip('/')}/", str(path).lstrip('/'))

    def _append_query(self, url: str, params: Dict[str, Any]) -> str:
        parsed = urlparse(url)
        merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in (params or {}).items():
            if value is not None:
                merged[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))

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
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {
            "mode", "operation", "path", "endpoint", "interface", "service", "resource", "resource_path", "record_id", "id", "key",
            "method", "params", "headers", "limit", "offset", "json", "body", "timeout_seconds", "response_mode", "record_path",
            "include_response_headers", "max_pages", "pagination", "soap_action", "soap_operation", "soap_body", "soap_params", "envelope",
            "content_type",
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

    def _merge_pagination(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base = self._normalize_pagination(self.config.get("pagination"))
        override = self._normalize_pagination(query.get("pagination")) if query.get("pagination") not in (None, "") else {}
        merged = dict(base)
        merged.update(override)
        return merged

    def _normalize_pagination(self, value: Any) -> Dict[str, Any]:
        pagination = self._coerce_mapping(value, field="pagination") if value not in (None, "") else {}
        pagination.setdefault("strategy", "none")
        if str(pagination["strategy"]).lower() not in {"none", "next_link", "offset_limit"}:
            raise ConfigError("pagination.strategy must be 'none', 'next_link', or 'offset_limit'")
        return pagination

    def _build_soap_envelope(self, query: Dict[str, Any]) -> str:
        if query.get("envelope") not in (None, ""):
            return str(query["envelope"])
        soap_body = query.get("soap_body")
        soap_params = query.get("soap_params")
        operation = query.get("soap_operation") or self.config.get("soap_operation")
        if soap_body not in (None, ""):
            body_xml = str(soap_body)
        elif operation not in (None, ""):
            body_xml = f"<{operation}>{self._dict_to_xml(soap_params)}</{operation}>"
        else:
            body_xml = self._dict_to_xml(soap_params)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">'
            '<soapenv:Header/>'
            f'<soapenv:Body>{body_xml}</soapenv:Body>'
            '</soapenv:Envelope>'
        )

    def _dict_to_xml(self, value: Any, *, tag: Optional[str] = None) -> str:
        if value in (None, ""):
            return "" if tag is None else f"<{tag}/>"
        if isinstance(value, list):
            return "".join(self._dict_to_xml(item, tag=tag) for item in value)
        if isinstance(value, dict):
            if tag is None:
                return "".join(self._dict_to_xml(v, tag=str(k)) for k, v in value.items())
            inner = "".join(self._dict_to_xml(v, tag=str(k)) for k, v in value.items())
            return f"<{tag}>{inner}</{tag}>"
        text = self._xml_escape(str(value))
        if tag is None:
            return text
        return f"<{tag}>{text}</{tag}>"

    def _xml_escape(self, value: str) -> str:
        return (
            str(value)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&apos;")
        )

    def _soap_body_element(self, root: ET.Element) -> Optional[ET.Element]:
        for element in root.iter():
            if self._strip_ns(element.tag).lower() == "body":
                return element
        return None

    def _find_soap_fault(self, root: ET.Element) -> Optional[Dict[str, Any]]:
        for element in root.iter():
            if self._strip_ns(element.tag).lower() == "fault":
                return self._xml_to_value(element)
        return None

    def _xml_to_value(self, element: ET.Element) -> Dict[str, Any]:
        children = list(element)
        payload: Dict[str, Any] = {"tag": self._strip_ns(element.tag)}
        if element.attrib:
            payload["attributes"] = {self._strip_ns(k): v for k, v in element.attrib.items()}
        text = (element.text or "").strip()
        if children:
            grouped: Dict[str, List[Any]] = {}
            for child in children:
                key = self._strip_ns(child.tag)
                grouped.setdefault(key, []).append(self._xml_to_value(child))
            payload["children"] = {k: v[0] if len(v) == 1 else v for k, v in grouped.items()}
            if text:
                payload["text"] = text
        elif text:
            payload["text"] = text
        else:
            payload["text"] = ""
        return payload

    def _strip_ns(self, value: str) -> str:
        text = str(value)
        if "}" in text:
            return text.split("}", 1)[1]
        if ":" in text:
            return text.split(":", 1)[1]
        return text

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

    def _link_href(self, links: Any, rel: str) -> Optional[str]:
        for item in links or []:
            if isinstance(item, dict) and str(item.get("rel", "")).lower() == rel.lower() and item.get("href"):
                return str(item["href"])
        return None

    def _looks_like_json(self, content_type: str, text: str) -> bool:
        if content_type.endswith("/json") or content_type.endswith("+json"):
            return True
        stripped = (text or "").strip()
        return stripped.startswith("{") or stripped.startswith("[")

    def _looks_like_xml(self, content_type: str, text: str) -> bool:
        if "xml" in content_type:
            return True
        stripped = (text or "").lstrip()
        return stripped.startswith("<?xml") or stripped.startswith("<")

    def _response_preview(self, response: requests.Response) -> str:
        content_type = response.headers.get("Content-Type", "")
        if self._looks_like_json(content_type, response.text) or self._looks_like_xml(content_type, response.text) or content_type.startswith("text/"):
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
        if any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password", "session", "passwd")):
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

    def _coerce_list(self, value: Any, *, field: str) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item) for item in value if str(item).strip()]
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        raise ConfigError(f"{field} must be a list or comma-separated string")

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

    def _normalize_auth_mode(self, value: Any) -> str:
        normalized = str(value or "basic").strip().lower()
        aliases = {
            "userpass": "basic",
            "username_password": "basic",
            "token": "bearer",
            "header": "custom_header",
        }
        normalized = aliases.get(normalized, normalized)
        if normalized not in {"none", "basic", "bearer", "custom_header"}:
            raise ConfigError("auth_mode must be one of: none, basic, bearer, custom_header")
        return normalized

    def _normalize_path(self, value: Any) -> str:
        text = str(value or "/").strip()
        if text.startswith(("http://", "https://")):
            return text
        return text if text.startswith("/") else f"/{text}"

    def _normalize_optional_path(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        return self._normalize_path(value)

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _snake_case(self, value: str) -> str:
        out = []
        for char in str(value):
            if char.isupper():
                if out:
                    out.append("_")
                out.append(char.lower())
            else:
                out.append(char)
        return "".join(out)

    def _public_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        public = dict(request_spec)
        public["headers"] = self._sanitize_headers(public.get("headers"))
        if "data" in public and isinstance(public["data"], str) and public.get("mode") == "soap":
            public["data"] = public["data"][:2000]
        public["json"] = self._sanitize_for_log(public.get("json"), key_name="json")
        public["params"] = self._sanitize_for_log(public.get("params"), key_name="params")
        return public

    def _base64(self, raw: bytes) -> str:
        import base64
        return base64.b64encode(raw).decode("ascii")

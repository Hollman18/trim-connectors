from __future__ import annotations

import base64
import importlib
import json
import time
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


class SAPS4HANAConnector(BaseConnector):
    connector_id = "sap_s4hana"
    auth_type = "credentials"
    category = "erp"
    timeout_seconds = 30
    max_retries = 3
    REDACTED_KEYS = {
        "authorization",
        "proxy-authorization",
        "x-csrf-token",
        "api-key",
        "x-api-key",
        "cookie",
        "set-cookie",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.transport: str = "odata"
        self._driver_name: Optional[str] = None
        self._last_connect_error: Optional[Dict[str, Any]] = None

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self.config = {}
        self._driver_name = None
        self._last_connect_error = None
        try:
            resolved = self._resolve_nested_env_values(dict(config or {}))
            self.transport = self._normalize_transport(resolved.get("transport") or resolved.get("mode") or "odata")
            self.timeout_seconds = self._coerce_int(resolved.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
            self.retry_policy.total_time_budget_seconds = self._coerce_float(
                resolved.get("retry_total_time_budget_seconds", self.timeout_seconds),
                field="retry_total_time_budget_seconds",
                minimum=0.0,
            )
            self.retry_policy.max_retries = self._coerce_int(resolved.get("max_retries", self.max_retries), field="max_retries", minimum=0)
            self.retry_policy.base_delay_seconds = self._coerce_float(
                resolved.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds),
                field="retry_base_delay_seconds",
                minimum=0.0,
            )
            self.retry_policy.backoff_multiplier = self._coerce_float(
                resolved.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier),
                field="retry_backoff_multiplier",
                minimum=1.0,
            )
            self.retry_policy.max_delay_seconds = self._coerce_float(
                resolved.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds),
                field="retry_max_delay_seconds",
                minimum=0.0,
            )
            self.config = resolved
            self.client = None
            self._driver_name = None

            if self.transport == "rfc":
                connected = self._connect_rfc(resolved)
            else:
                connected = self._connect_http(resolved)
            if connected and not resolved.get("dry_run", False) and self._coerce_bool(resolved.get("connect_preflight", False), field="connect_preflight"):
                self._preflight_connection()
            return connected
        except Exception as exc:
            error_payload = self._error_payload(exc)
            self._last_connect_error = error_payload
            log_event(
                "error",
                "sap_s4hana.connect.failed",
                connector=self.connector_id,
                transport=getattr(self, "transport", "unknown"),
                error=error_payload,
                config=self._sanitize_for_log(self._resolve_nested_env_values(dict(config or {}))),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self._driver_name = None
            return False

    def disconnect(self) -> None:
        if isinstance(self.client, dict):
            session = self.client.get("session")
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        elif self.client is not None and hasattr(self.client, "close"):
            try:
                self.client.close()
            except Exception:
                pass
        self.config = {}
        self._driver_name = None
        self._last_connect_error = None
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="sap")
        try:
            effective_query = self._resolve_nested_env_values(dict(query or {}))
            if effective_query.get("dry_run", False):
                if self.transport == "rfc":
                    record = {
                        "transport": "rfc",
                        "function": effective_query.get("function") or effective_query.get("bapi") or "STFC_CONNECTION",
                        "params": self._sanitize_for_log(effective_query.get("params") or {}),
                        "result": "ok",
                    }
                    return self.ok(source, "raw", [record], {"mode": "dry_run"}, time.time() - start)
                request_spec = self._build_http_request_spec(effective_query, allow_unconnected=True)
                return self.ok(
                    source,
                    "raw",
                    [{
                        "transport": "odata",
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    {"mode": "dry_run", "request": self._public_request_spec(request_spec)},
                    time.time() - start,
                )

            self._ensure_connected()
            if self.transport == "rfc":
                payload = self._read_rfc(effective_query)
            else:
                payload = self._read_http(effective_query)
            return self.ok(source, "raw", payload["records"], payload["metadata"], time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "sap_s4hana.read.failed",
                connector=self.connector_id,
                transport=self.transport,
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
        source = self._last_source or self.source(source_type="erp", vendor="sap")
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
            self._ensure_connected()
            if self.transport == "rfc":
                function_name = str(self.config.get("test_function", "STFC_CONNECTION"))
                params = self._coerce_mapping(self.config.get("test_params"), field="test_params")
                params.setdefault("REQUTEXT", "trim-connectors")
                result, meta = self.with_retry(lambda: self.client.call(function_name, **params))
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "connected",
                        "transport": "rfc",
                        "function": function_name,
                        "echo": result.get("ECHOTEXT") if isinstance(result, dict) else None,
                    }],
                    {"retry": meta, "result_keys": sorted(result.keys())[:20] if isinstance(result, dict) else []},
                    time.time() - start,
                )

            health_path = self.config.get("healthcheck_path") or "$metadata"
            request_spec = self._build_http_request_spec({
                "path": health_path,
                "method": self.config.get("healthcheck_method", "GET"),
                "response_mode": self.config.get("healthcheck_response_mode", "text"),
            })
            response = self._request_once(request_spec)
            payload = self._normalize_http_response(response, request_spec)
            record = {
                "test": "connected",
                "transport": "odata",
                "status_code": response.status_code,
                "content_type": payload["content_type"],
                "path": health_path,
            }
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
        source = self._last_source or self.source(source_type="erp", vendor="sap")
        try:
            items: List[dict] = []
            profiles = sorted(self._profiles().keys())
            if profiles:
                items.append({
                    "type": "profiles",
                    "available_profiles": profiles,
                    "transport": self.transport,
                    "source": source,
                })

            if self.transport == "rfc":
                if self.config.get("allowed_functions"):
                    items.append({
                        "type": "allowed_functions",
                        "functions": list(self.config.get("allowed_functions") or []),
                        "transport": "rfc",
                        "source": source,
                    })
                if self.connected and self.client is not None:
                    items.append({
                        "type": "limitations",
                        "transport": "rfc",
                        "note": "Automated RFC/BAPI discovery is intentionally conservative; many SAP landscapes restrict metadata introspection. Configure allowed_functions explicitly.",
                        "source": source,
                    })
                return items or [{"hint": "Configure allowed_functions for controlled RFC/BAPI discovery."}]

            if not self.connected or not self.client:
                return items or [{"hint": "Connect first to inspect the service document or $metadata."}]

            service_doc_path = self.config.get("service_document_path") or "/"
            metadata_path = self.config.get("metadata_path") or "$metadata"
            if self._coerce_bool(self.config.get("discover_service_document", True), field="discover_service_document"):
                items.extend(self._discover_http_document(service_doc_path, response_mode="json"))
            if self._coerce_bool(self.config.get("discover_metadata", True), field="discover_metadata"):
                items.extend(self._discover_http_document(metadata_path, response_mode="text"))
            if not items:
                items.append({"hint": "Enable discover_service_document and/or discover_metadata to inspect remote metadata.", "source": source})
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _connect_http(self, config: Dict[str, Any]) -> bool:
        self.require(config, ["base_url"])
        base_url = str(config["base_url"]).rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ConfigError("base_url must start with http:// or https://")

        auth = self._build_http_auth(config)
        session = requests.Session()
        session.headers.update({
            "Accept": str(config.get("accept", "application/json, application/xml, text/xml;q=0.9, */*;q=0.8")),
            "User-Agent": str(config.get("user_agent", "trim-connectors-sap-s4hana/1.0")),
        })
        session.headers.update(self._coerce_mapping(config.get("headers"), field="headers"))
        session.auth = auth.get("requests_auth")
        for key, value in auth.get("headers", {}).items():
            session.headers[key] = value
        sap_client = config.get("sap_client") or config.get("client")
        if sap_client not in (None, ""):
            session.headers.setdefault("sap-client", str(sap_client))
        session.verify = self._coerce_bool(config.get("verify_tls", True), field="verify_tls")

        service_path = str(config.get("service_path") or "").strip()
        if service_path and not service_path.startswith("/"):
            service_path = f"/{service_path}"

        self.client = {
            "kind": "http",
            "base_url": base_url,
            "service_path": service_path.rstrip("/"),
            "session": session,
            "auth": auth,
            "default_params": self._coerce_mapping(config.get("default_params"), field="default_params"),
            "profiles": self._validate_profiles(config.get("profiles")),
        }
        self._driver_name = "requests"
        self.source(
            host=base_url,
            source_type="erp",
            vendor="sap",
            extra={
                "transport": "odata",
                "service_path": self.client["service_path"] or "/",
            },
        )
        log_event(
            "info",
            "sap_s4hana.connect.success",
            connector=self.connector_id,
            transport="odata",
            base_url=base_url,
            service_path=self.client["service_path"] or "/",
            auth_mode=auth.get("mode"),
            verify_tls=session.verify,
            headers=self._sanitize_headers(session.headers),
        )
        self.connected = True
        return True

    def _connect_rfc(self, config: Dict[str, Any]) -> bool:
        required = ["ashost", "sysnr", "client", "user", "passwd"]
        self.require(config, required)
        try:
            pyrfc = importlib.import_module("pyrfc")
        except ModuleNotFoundError as exc:
            raise ConfigError("pyrfc is required for transport=rfc and also needs SAP NW RFC SDK installed locally") from exc

        connection_params = {
            "ashost": str(config["ashost"]),
            "sysnr": str(config["sysnr"]),
            "client": str(config["client"]),
            "user": str(config["user"]),
            "passwd": str(config["passwd"]),
            "lang": str(config.get("lang", "EN")),
        }
        optional_fields = ["mshost", "msserv", "group", "saprouter", "trace", "dest", "snc_mode", "snc_partnername", "snc_qop", "peak_limit"]
        for field in optional_fields:
            if config.get(field) not in (None, ""):
                connection_params[field] = config[field]

        conn, meta = self.with_retry(lambda: pyrfc.Connection(**connection_params))
        self.client = conn
        self._driver_name = "pyrfc"
        self.source(
            host=str(config["ashost"]),
            source_type="erp",
            vendor="sap",
            extra={
                "transport": "rfc",
                "client": str(config["client"]),
                "sysnr": str(config["sysnr"]),
            },
        )
        log_event(
            "info",
            "sap_s4hana.connect.success",
            connector=self.connector_id,
            transport="rfc",
            host=str(config["ashost"]),
            sysnr=str(config["sysnr"]),
            client=str(config["client"]),
            retry=meta,
        )
        self.connected = True
        return True

    def _preflight_connection(self) -> None:
        if self.transport == "rfc":
            function_name = str(self.config.get("test_function", "STFC_CONNECTION"))
            params = self._coerce_mapping(self.config.get("test_params"), field="test_params")
            params.setdefault("REQUTEXT", "trim-connectors")
            self.client.call(function_name, **params)
            return
        health_path = self.config.get("healthcheck_path") or "$metadata"
        request_spec = self._build_http_request_spec({
            "path": health_path,
            "method": self.config.get("healthcheck_method", "GET"),
            "response_mode": self.config.get("healthcheck_response_mode", "text"),
        })
        response = self._request_once(request_spec)
        self._normalize_http_response(response, request_spec)

    def _read_http(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective_query = self._apply_profile(query)
        request_spec = self._build_http_request_spec(effective_query)
        pagination = self._merge_pagination(effective_query)
        records: List[dict] = []
        page_summaries: List[dict] = []
        next_request: Optional[Dict[str, Any]] = dict(request_spec)
        pages_fetched = 0
        max_pages = pagination["max_pages"]

        while next_request and pages_fetched < max_pages:
            response = self._request_once(next_request)
            payload = self._normalize_http_response(response, next_request)
            pages_fetched += 1
            records.extend(payload["records"])
            page_summaries.append({
                "page": pages_fetched,
                "status_code": response.status_code,
                "record_count": len(payload["records"]),
                "url": response.url,
            })
            next_request = self._next_odata_request(next_request, response, payload, pagination)

        metadata = {
            "transport": "odata",
            "method": request_spec["method"],
            "url": request_spec["url"],
            "pages_fetched": pages_fetched,
            "page_summaries": page_summaries,
            "pagination": pagination,
        }
        if page_summaries:
            metadata["status_code"] = page_summaries[-1]["status_code"]
        if effective_query.get("profile"):
            metadata["profile"] = effective_query["profile"]
        return {"records": records, "metadata": metadata}

    def _read_rfc(self, query: Dict[str, Any]) -> Dict[str, Any]:
        function_name = str(query.get("function") or query.get("bapi") or "STFC_CONNECTION")
        params = self._coerce_mapping(query.get("params"), field="query.params")
        result, meta = self.with_retry(lambda: self.client.call(function_name, **params))
        records = [{
            "transport": "rfc",
            "function": function_name,
            "result": result if isinstance(result, dict) else {"value": result},
        }]
        return {
            "records": records,
            "metadata": {
                "transport": "rfc",
                "function": function_name,
                "retry": meta,
                "param_keys": sorted(params.keys()),
                "result_keys": sorted(result.keys())[:50] if isinstance(result, dict) else [],
            },
        }

    def _discover_http_document(self, path: str, *, response_mode: str) -> List[dict]:
        source = self._last_source or self.source(source_type="erp", vendor="sap")
        request_spec = self._build_http_request_spec({"path": path, "method": "GET", "response_mode": response_mode})
        response = self._request_once(request_spec)
        payload = self._normalize_http_response(response, request_spec)
        if response_mode == "json":
            record = payload["records"][0] if payload["records"] else {}
            if isinstance(record, dict):
                entities = []
                for key in ("d", "value"):
                    value = record.get(key)
                    if isinstance(value, list):
                        entities = value
                        break
                preview = []
                for item in entities[:20]:
                    if isinstance(item, dict):
                        preview.append(item)
                return [{
                    "type": "service_document",
                    "path": path,
                    "transport": "odata",
                    "status_code": response.status_code,
                    "entity_count_preview": len(preview),
                    "entities_preview": preview,
                    "source": source,
                }]
        text_record = payload["records"][0] if payload["records"] else {}
        text = text_record.get("content", "") if isinstance(text_record, dict) else str(text_record)
        entity_types = text.count("<EntityType")
        entity_sets = text.count("<EntitySet")
        return [{
            "type": "metadata",
            "path": path,
            "transport": "odata",
            "status_code": response.status_code,
            "entity_type_count": entity_types,
            "entity_set_count": entity_sets,
            "preview": text[:1000],
            "source": source,
        }]

    def _build_http_auth(self, config: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(config.get("auth_mode") or "basic").lower()
        headers: Dict[str, str] = {}
        requests_auth = None

        if mode == "none":
            pass
        elif mode == "basic":
            username = config.get("username") or config.get("user")
            password = config.get("password") or config.get("passwd")
            if username in (None, "") or password in (None, ""):
                raise AuthError("username/user and password/passwd are required for auth_mode=basic")
            requests_auth = (str(username), str(password))
        elif mode in {"bearer", "token"}:
            token = config.get("access_token") or config.get("token")
            if not token:
                raise AuthError("access_token or token is required for bearer auth")
            headers["Authorization"] = f"Bearer {token}"
        elif mode == "oauth2_client_credentials":
            token_payload = self._fetch_oauth2_token(config)
            access_token = token_payload.get("access_token")
            if not access_token:
                raise AuthError("OAuth2 token response did not include access_token", details=token_payload)
            headers["Authorization"] = f"Bearer {access_token}"
        elif mode == "custom_header":
            header_name = config.get("auth_header_name")
            header_value = config.get("auth_header_value")
            if not header_name or header_value in (None, ""):
                raise AuthError("auth_header_name and auth_header_value are required for custom_header auth")
            headers[str(header_name)] = str(header_value)
        else:
            raise ConfigError(f"Unsupported auth_mode: {mode}")
        return {"mode": mode, "headers": headers, "requests_auth": requests_auth}

    def _fetch_oauth2_token(self, config: Dict[str, Any]) -> Dict[str, Any]:
        token_url = config.get("token_url")
        client_id = config.get("client_id")
        client_secret = config.get("client_secret")
        if not token_url or not client_id or not client_secret:
            raise AuthError("token_url, client_id and client_secret are required for oauth2_client_credentials")

        token_data = {
            "grant_type": config.get("grant_type", "client_credentials"),
            "client_id": client_id,
            "client_secret": client_secret,
        }
        if config.get("scope"):
            token_data["scope"] = config["scope"]
        extra_token_data = self._coerce_mapping(config.get("token_data"), field="token_data")
        token_data.update(extra_token_data)
        token_headers = {"Accept": "application/json"}
        token_headers.update(self._coerce_mapping(config.get("token_headers"), field="token_headers"))

        def _call_token_endpoint():
            response = requests.post(
                str(token_url),
                data=token_data,
                headers=token_headers,
                timeout=self.timeout_seconds,
                verify=self._coerce_bool(config.get("verify_tls", True), field="verify_tls"),
            )
            self._raise_for_status(response, "POST", str(token_url))
            return response

        response, _meta = self.with_retry(_call_token_endpoint)
        try:
            return response.json()
        except Exception as exc:
            raise AuthError("OAuth2 token endpoint did not return JSON", details={"status_code": response.status_code}) from exc

    def _build_http_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        method = str(query.get("method", "GET")).upper()
        path = query.get("path") or query.get("entity_set") or query.get("endpoint") or "/"
        if query.get("entity_set") and path == query.get("entity_set"):
            path = str(path).strip("/")
        if not isinstance(path, str):
            raise ConfigError("path must be a string")

        base_headers = dict(self.client["session"].headers) if isinstance(self.client, dict) else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))

        params = dict(self.client.get("default_params", {})) if isinstance(self.client, dict) else {}
        params.update(self._coerce_mapping(query.get("params"), field="query.params"))
        for option in ["$select", "$filter", "$top", "$skip", "$orderby", "$expand", "$format"]:
            simple_key = option.replace("$", "")
            if query.get(option) not in (None, ""):
                params[option] = query[option]
            elif query.get(simple_key) not in (None, ""):
                params[option] = query[simple_key]
        sap_client = query.get("sap_client") or self.config.get("sap_client") or self.config.get("client")
        if sap_client not in (None, ""):
            params.setdefault("sap-client", str(sap_client))

        timeout = self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001)
        response_mode = str(query.get("response_mode", self.config.get("response_mode", "json"))).lower()
        if response_mode not in {"json", "text", "binary", "auto"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")

        return {
            "method": method,
            "url": self._build_http_url(path) if isinstance(self.client, dict) else str(path),
            "headers": headers,
            "params": params,
            "timeout": timeout,
            "response_mode": response_mode,
            "record_path": query.get("record_path", self.config.get("record_path")),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 20000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
        }

    def _request_once(self, request_spec: Dict[str, Any]) -> requests.Response:
        session: requests.Session = self.client["session"]
        method = request_spec["method"]
        url = request_spec["url"]

        def _do_request():
            response = session.request(
                method,
                url,
                headers=request_spec.get("headers"),
                params=request_spec.get("params"),
                timeout=request_spec["timeout"],
            )
            self._raise_for_status(response, method, url)
            return response

        log_event(
            "info",
            "sap_s4hana.http.request",
            connector=self.connector_id,
            transport="odata",
            method=method,
            url=url,
            params=self._sanitize_for_log(request_spec.get("params")),
        )
        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "sap_s4hana.http.response",
            connector=self.connector_id,
            transport="odata",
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

    def _normalize_http_response(self, response: requests.Response, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        response_mode = request_spec.get("response_mode", "json")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        metadata = {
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
                text = text[:request_spec["text_truncate_at"]]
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
                    "content": base64.b64encode(raw).decode("ascii"),
                    "size_bytes": len(raw),
                    "preview_hex": raw[: request_spec["binary_preview_bytes"]].hex(),
                    "content_type": content_type or "application/octet-stream",
                }],
                "metadata": metadata,
                "content_type": content_type,
            }

        if response_mode == "auto" and not self._looks_like_json(content_type, response.text):
            return self._normalize_http_response(response, {**request_spec, "response_mode": "text"})

        try:
            body = response.json()
        except Exception as exc:
            raise ReadError("Response was expected to be JSON but could not be parsed", details={"url": response.url, "content_type": content_type}) from exc

        records = self._extract_http_records(body, request_spec.get("record_path"))
        metadata.update(self._extract_http_metadata(body))
        return {"records": records, "metadata": metadata, "content_type": content_type}

    def _extract_http_records(self, body: Any, record_path: Optional[str]) -> List[dict]:
        payload = body
        if record_path:
            payload = self._extract_path(body, str(record_path))
        elif isinstance(body, dict):
            if isinstance(body.get("value"), list):
                payload = body["value"]
            elif isinstance(body.get("d"), dict) and isinstance(body["d"].get("results"), list):
                payload = body["d"]["results"]
            elif isinstance(body.get("d"), list):
                payload = body["d"]

        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _extract_http_metadata(self, body: Any) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(body, dict):
            if "@odata.count" in body:
                metadata["count"] = body["@odata.count"]
            if "@odata.nextLink" in body:
                metadata["next_link"] = body["@odata.nextLink"]
            if isinstance(body.get("d"), dict) and body["d"].get("__next"):
                metadata["next_link"] = body["d"]["__next"]
            if isinstance(body.get("d"), dict) and body["d"].get("results") is not None:
                metadata["record_container"] = "d.results"
            elif body.get("value") is not None:
                metadata["record_container"] = "value"
        return metadata

    def _merge_pagination(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base = self._coerce_mapping(self.config.get("pagination"), field="pagination")
        override = self._coerce_mapping(query.get("pagination"), field="query.pagination")
        pagination = dict(base)
        pagination.update(override)
        pagination.setdefault("strategy", "odata_next_link")
        pagination.setdefault("max_pages", 1)
        pagination["max_pages"] = self._coerce_int(pagination["max_pages"], field="pagination.max_pages", minimum=1)
        return pagination

    def _next_odata_request(self, current_request: Dict[str, Any], response: requests.Response, payload: Dict[str, Any], pagination: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        strategy = str(pagination.get("strategy", "odata_next_link")).lower()
        if strategy == "none":
            return None
        if strategy != "odata_next_link":
            raise ConfigError("pagination.strategy must be 'none' or 'odata_next_link'")
        next_link = payload.get("metadata", {}).get("next_link")
        if not next_link:
            return None
        next_request = dict(current_request)
        next_request["url"] = self._build_http_url(str(next_link)) if not str(next_link).startswith(("http://", "https://")) else str(next_link)
        next_request["params"] = None
        return next_request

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
            "path", "entity_set", "endpoint", "method", "params", "headers", "$select", "$filter", "$top", "$skip", "$orderby", "$expand", "$format",
            "select", "filter", "top", "skip", "orderby", "expand", "format",
            "timeout_seconds", "response_mode", "record_path", "include_response_headers", "pagination",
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

    def _build_http_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        service_root = self.client["base_url"]
        if self.client.get("service_path"):
            service_root = urljoin(f"{service_root}/", self.client["service_path"].lstrip("/"))
        return urljoin(f"{service_root.rstrip('/')}/", path.lstrip("/"))

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _normalize_transport(self, value: Any) -> str:
        transport = str(value or "odata").strip().lower().replace("rest", "odata")
        aliases = {
            "http": "odata",
            "https": "odata",
            "soap": "odata",
            "bapi": "rfc",
        }
        return aliases.get(transport, transport)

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

    def _looks_like_json(self, content_type: str, text: str) -> bool:
        if content_type.endswith("/json") or content_type.endswith("+json"):
            return True
        stripped = (text or "").strip()
        return stripped.startswith("{") or stripped.startswith("[")

    def _response_preview(self, response: requests.Response) -> str:
        content_type = response.headers.get("Content-Type", "")
        if self._looks_like_json(content_type, response.text) or content_type.startswith("text/") or content_type.endswith("xml"):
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
            if lowered in self.REDACTED_KEYS or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "passwd", "password")):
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
        if any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "passwd", "password")):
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

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

    def _public_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        public = dict(request_spec)
        public["headers"] = self._sanitize_headers(public.get("headers"))
        return public

from __future__ import annotations

import base64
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


class RESTAPIConnector(BaseConnector):
    connector_id = "rest_api"
    auth_type = "apikey"
    category = "integrations"
    timeout_seconds = 30
    max_retries = 3
    REDACTED_HEADER_NAMES = {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "apikey",
        "x-auth-token",
        "x-access-token",
        "cookie",
        "set-cookie",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            resolved = self._resolve_nested_env_values(self.resolve_config(config))
            self.require(resolved, ["base_url"])
            base_url = str(resolved["base_url"]).rstrip("/")
            if not base_url.startswith(("http://", "https://")):
                raise ConfigError("base_url must start with http:// or https://")

            self.timeout_seconds = self._coerce_int(resolved.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
            self.retry_policy.total_time_budget_seconds = self._coerce_float(
                resolved.get("retry_total_time_budget_seconds", max(self.timeout_seconds, self.timeout_seconds)),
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

            auth = self._build_auth(resolved)
            session = requests.Session()
            session.headers.update(self._coerce_mapping(resolved.get("headers"), field="headers"))
            if resolved.get("accept"):
                session.headers.setdefault("Accept", str(resolved["accept"]))
            else:
                session.headers.setdefault("Accept", "application/json, text/plain;q=0.9, */*;q=0.8")
            if resolved.get("user_agent"):
                session.headers["User-Agent"] = str(resolved["user_agent"])
            session.auth = auth.get("requests_auth")
            for key, value in auth.get("headers", {}).items():
                session.headers[key] = value

            verify_tls = self._coerce_bool(resolved.get("verify_tls", True), field="verify_tls")
            session.verify = verify_tls

            self.config = resolved
            self.client = {
                "base_url": base_url,
                "session": session,
                "verify_tls": verify_tls,
                "auth": auth,
                "default_params": self._coerce_mapping(resolved.get("default_params"), field="default_params"),
                "pagination": self._coerce_optional_mapping(resolved.get("pagination"), field="pagination") or {},
                "profiles": self._validate_profiles(resolved.get("profiles")),
            }
            self.source(host=base_url, source_type="api", vendor=resolved.get("vendor", "generic"))
            log_event(
                "info",
                "rest_api.connect.success",
                connector=self.connector_id,
                base_url=base_url,
                auth_mode=auth.get("mode"),
                verify_tls=verify_tls,
                headers=self._sanitize_headers(session.headers),
            )
            self.connected = True
            return True
        except Exception as exc:
            log_event(
                "error",
                "rest_api.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(self._resolve_nested_env_values(dict(config or {}))),
            )
            self.connected = False
            self.client = None
            self.config = {}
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
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="api")
        try:
            effective_query = self._apply_profile(query)
            if effective_query.get("dry_run", False):
                request_spec = self._build_request_spec(effective_query, allow_unconnected=True)
                metadata = {"mode": "dry_run", "request": self._public_request_spec(request_spec)}
                if effective_query.get("profile"):
                    metadata["profile"] = effective_query["profile"]
                return self.ok(
                    source,
                    "raw",
                    [{
                        "path": effective_query.get("path", "/"),
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    metadata,
                    time.time() - start,
                )
            self._ensure_connected()
            request_spec = self._build_request_spec(effective_query)
            pagination = self._merge_pagination(effective_query)
            records, metadata = self._execute_paginated(request_spec, pagination)
            if effective_query.get("profile"):
                metadata["profile"] = effective_query["profile"]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "rest_api.read.failed",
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
        source = self._last_source or self.source(source_type="api")
        try:
            self._ensure_connected()
            health_path = self.config.get("healthcheck_path")
            if self.config.get("dry_run", False) or not health_path:
                return self.ok(
                    source,
                    "raw",
                    [{"test": "configured", "base_url": self.client["base_url"]}],
                    {"mode": "configuration" if not health_path else "dry_run"},
                    time.time() - start,
                )
            request_spec = self._build_request_spec({
                "path": health_path,
                "method": self.config.get("healthcheck_method", "GET"),
                "params": self.config.get("healthcheck_params"),
                "headers": self.config.get("healthcheck_headers"),
            })
            response = self._request_once(request_spec)
            payload = self._normalize_response(response, request_spec)
            record = {
                "test": "connected",
                "status_code": response.status_code,
                "content_type": payload["content_type"],
            }
            if payload["records"]:
                record["sample"] = payload["records"][0]
            return self.ok(source, "raw", [record], {"healthcheck_path": health_path}, time.time() - start)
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
        source = self._last_source or self.source(source_type="api")
        try:
            items: List[dict] = []
            profiles = sorted((self.client or {}).get("profiles", {}).keys()) if isinstance(self.client, dict) else []
            if profiles:
                items.append({
                    "type": "profiles",
                    "available_profiles": profiles,
                    "note": "Profiles provide reusable request templates for known endpoints or pagination patterns.",
                    "source": source,
                })
            if not self.connected or not self.client:
                return items or [{"hint": "Connect first to inspect OpenAPI or discovery endpoints."}]
            docs_path = self.config.get("openapi_path") or self.config.get("discovery_path")
            if not docs_path:
                if items:
                    items.append({"type": "limitations", "note": "Set openapi_path or discovery_path to retrieve remote API metadata.", "source": source})
                return items or [{"hint": "Set openapi_path or discovery_path to retrieve API metadata."}]
            request_spec = self._build_request_spec({"path": docs_path, "method": "GET"})
            response = self._request_once(request_spec)
            payload = self._normalize_response(response, request_spec)
            items.extend(self._discovery_items_from_payload(docs_path, response, payload, source))
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective_query = dict(query or {})
        profile_name = effective_query.get("profile")
        if profile_name in (None, ""):
            return effective_query
        profiles = (self.client or {}).get("profiles", {}) if isinstance(self.client, dict) else {}
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = self._deep_merge_dicts(dict(profile), effective_query)
        merged["profile"] = str(profile_name)
        return merged

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise ConfigError("Connector is not connected")

    def _build_auth(self, config: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(config.get("auth_mode") or "none").lower()
        auth_headers: Dict[str, str] = {}
        requests_auth = None

        if mode == "none":
            pass
        elif mode == "apikey":
            api_key = config.get("api_key")
            if not api_key:
                raise AuthError("api_key is required for auth_mode=apikey")
            api_key_location = str(config.get("api_key_location", "header")).lower()
            api_key_name = str(config.get("api_key_name", "X-API-Key"))
            api_key_prefix = str(config.get("api_key_prefix", ""))
            api_key_value = f"{api_key_prefix}{api_key}" if api_key_prefix else str(api_key)
            if api_key_location == "header":
                auth_headers[api_key_name] = api_key_value
            elif api_key_location != "query":
                raise ConfigError("api_key_location must be 'header' or 'query'")
        elif mode in {"bearer", "token"}:
            token = config.get("access_token") or config.get("token")
            if not token:
                raise AuthError("access_token or token is required for bearer auth")
            auth_headers["Authorization"] = f"Bearer {token}"
        elif mode == "basic":
            username = config.get("username")
            password = config.get("password")
            if username in (None, "") or password in (None, ""):
                raise AuthError("username and password are required for basic auth")
            requests_auth = (str(username), str(password))
        elif mode == "oauth2_client_credentials":
            token_payload = self._fetch_oauth2_token(config)
            access_token = token_payload.get("access_token")
            if not access_token:
                raise AuthError("OAuth2 token response did not include access_token", details=token_payload)
            auth_headers["Authorization"] = f"Bearer {access_token}"
        elif mode == "custom_header":
            header_name = config.get("auth_header_name")
            header_value = config.get("auth_header_value")
            if not header_name or header_value in (None, ""):
                raise AuthError("auth_header_name and auth_header_value are required for custom_header auth")
            auth_headers[str(header_name)] = str(header_value)
        else:
            raise ConfigError(f"Unsupported auth_mode: {mode}")

        return {
            "mode": mode,
            "headers": auth_headers,
            "requests_auth": requests_auth,
        }

    def _fetch_oauth2_token(self, config: Dict[str, Any]) -> Dict[str, Any]:
        token_url = config.get("token_url")
        client_id = config.get("client_id")
        client_secret = config.get("client_secret")
        if not token_url or not client_id or not client_secret:
            raise AuthError("token_url, client_id and client_secret are required for oauth2_client_credentials")

        token_data = {
            "grant_type": config.get("grant_type", "client_credentials"),
        }
        if self._coerce_bool(config.get("send_client_credentials_in_body", True), field="send_client_credentials_in_body"):
            token_data["client_id"] = client_id
            token_data["client_secret"] = client_secret
        if config.get("scope"):
            token_data["scope"] = config["scope"]
        if config.get("audience"):
            token_data["audience"] = config["audience"]
        extra_token_data = self._coerce_mapping(config.get("token_data"), field="token_data")
        token_data.update(extra_token_data)

        token_headers = {"Accept": "application/json"}
        token_headers.update(self._coerce_mapping(config.get("token_headers"), field="token_headers"))
        if self._coerce_bool(config.get("token_use_basic_auth", False), field="token_use_basic_auth"):
            basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
            token_headers["Authorization"] = f"Basic {basic}"

        token_body_format = str(config.get("token_body_format", "form")).lower()
        if token_body_format not in {"form", "json"}:
            raise ConfigError("token_body_format must be 'form' or 'json'")

        def _call_token_endpoint():
            kwargs = {
                "headers": token_headers,
                "timeout": self.timeout_seconds,
                "verify": self._coerce_bool(config.get("verify_tls", True), field="verify_tls"),
            }
            if token_body_format == "json":
                kwargs["json"] = token_data
            else:
                kwargs["data"] = token_data
            resp = requests.post(token_url, **kwargs)
            self._raise_for_status(resp, "POST", token_url)
            return resp

        response, _meta = self.with_retry(_call_token_endpoint)
        try:
            payload = response.json()
        except Exception as exc:
            raise AuthError("OAuth2 token endpoint did not return JSON", details={"status_code": response.status_code}) from exc
        return payload

    def _build_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()

        method = str(query.get("method", "GET")).upper()
        path = query.get("path") or query.get("endpoint") or "/"
        if not isinstance(path, str):
            raise ConfigError("path must be a string")

        base_headers = dict(self.client["session"].headers) if self.client else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))

        params = dict(self.client.get("default_params", {})) if self.client else {}
        params.update(self._coerce_mapping(query.get("params"), field="query.params"))
        auth = self.client.get("auth", {}) if self.client else self._build_auth(self.config)
        if auth.get("mode") == "apikey" and str(self.config.get("api_key_location", "header")).lower() == "query":
            params[str(self.config.get("api_key_name", "api_key"))] = self._api_key_query_value()

        data = self._coerce_optional_mapping(query.get("data"), field="query.data")
        form = self._coerce_optional_mapping(query.get("form"), field="query.form")
        json_body = query.get("json")
        if isinstance(json_body, str):
            try:
                json_body = json.loads(json_body)
            except json.JSONDecodeError:
                pass
        body = query.get("body")
        if body is None and query.get("body_base64"):
            body = base64.b64decode(query["body_base64"])
        if body is not None and isinstance(body, dict):
            body = json.dumps(body)

        body_modes_used = sum(1 for item in (json_body is not None, form is not None, data is not None, body is not None) if item)
        if body_modes_used > 1:
            raise ConfigError("Use only one request body mode: json, form, data or body/body_base64")

        timeout = self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001)
        response_mode = str(query.get("response_mode", self.config.get("response_mode", "auto"))).lower()
        if response_mode not in {"auto", "json", "text", "binary"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")

        return {
            "method": method,
            "url": self._build_url(path) if self.client else str(path),
            "headers": headers,
            "params": params,
            "json": json_body,
            "data": form or data or body,
            "timeout": timeout,
            "allow_redirects": self._coerce_bool(query.get("allow_redirects", True), field="allow_redirects"),
            "response_mode": response_mode,
            "record_path": query.get("record_path", self.config.get("record_path")),
            "metadata_path": query.get("metadata_path", self.config.get("metadata_path")),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "binary_encoding": str(query.get("binary_encoding", self.config.get("binary_encoding", "base64"))).lower(),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 10000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
        }

    def _execute_paginated(self, request_spec: Dict[str, Any], pagination: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        max_pages = max(1, int(pagination.get("max_pages", 1)))
        records: List[dict] = []
        page_summaries: List[dict] = []
        visited_urls: List[str] = []
        next_request = dict(request_spec)
        pages_fetched = 0
        last_payload_metadata: Dict[str, Any] = {}
        content_type: Optional[str] = None

        while next_request and pages_fetched < max_pages:
            response = self._request_once(next_request)
            payload = self._normalize_response(response, next_request)
            pages_fetched += 1
            records.extend(payload["records"])
            last_payload_metadata = dict(payload.get("metadata") or {})
            content_type = payload.get("content_type") or content_type
            visited_urls.append(response.url)
            page_summaries.append(
                {
                    "page": pages_fetched,
                    "status_code": response.status_code,
                    "record_count": len(payload["records"]),
                    "url": response.url,
                }
            )
            next_request = self._next_request(next_request, response, payload, pagination)

        metadata = {
            "method": request_spec["method"],
            "url": request_spec["url"],
            "request_url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            "pages_fetched": pages_fetched,
            "record_count": len(records),
            "visited_urls": visited_urls,
            "page_summaries": page_summaries,
            "pagination": {k: v for k, v in pagination.items() if k != "cursor_param" or v},
        }
        metadata.update(last_payload_metadata)
        if content_type:
            metadata["content_type"] = content_type
        if page_summaries:
            metadata["status_code"] = page_summaries[-1]["status_code"]
        return records, metadata

    def _request_once(self, request_spec: Dict[str, Any]) -> requests.Response:
        session: requests.Session = self.client["session"]
        method = request_spec["method"]
        url = request_spec["url"]

        def _do_request():
            response = session.request(
                method,
                url,
                headers=request_spec["headers"],
                params=request_spec.get("params"),
                json=request_spec.get("json"),
                data=request_spec.get("data"),
                timeout=request_spec["timeout"],
                allow_redirects=request_spec.get("allow_redirects", True),
            )
            self._raise_for_status(response, method, url)
            return response

        log_event("info", "rest_api.request", connector=self.connector_id, method=method, url=url, params=self._sanitize_for_log(request_spec.get("params")))
        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "rest_api.response",
            connector=self.connector_id,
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

    def _normalize_response(self, response: requests.Response, request_spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        request_spec = request_spec or {}
        response_mode = request_spec.get("response_mode", "auto")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        metadata = {
            "content_type": content_type or None,
            "status_code": response.status_code,
            "url": response.url,
        }
        if request_spec.get("include_response_headers"):
            metadata["response_headers"] = dict(response.headers)

        if response_mode == "json" or (response_mode == "auto" and self._looks_like_json(content_type, response.text)):
            try:
                payload = response.json()
            except Exception as exc:
                raise ReadError("Response was expected to be JSON but could not be parsed", details={"url": response.url, "content_type": content_type}) from exc
            records = self._extract_records(payload, request_spec.get("record_path"))
            extra_metadata = self._extract_metadata(payload, request_spec.get("metadata_path"))
            metadata.update(extra_metadata)
            return {"records": records, "metadata": metadata, "content_type": content_type}

        if response_mode == "text" or self._is_textual(content_type):
            text = response.text
            truncate_at = request_spec.get("text_truncate_at", 10000)
            truncated = len(text) > truncate_at
            if truncated:
                text = text[:truncate_at]
            record = {
                "type": "text",
                "content": text,
                "truncated": truncated,
                "content_type": content_type or "text/plain",
            }
            metadata["content_length"] = len(response.content)
            return {"records": [record], "metadata": metadata, "content_type": content_type}

        preview_bytes = int(request_spec.get("binary_preview_bytes", 256))
        binary_encoding = request_spec.get("binary_encoding", "base64")
        raw = response.content or b""
        if binary_encoding == "base64":
            encoded = base64.b64encode(raw).decode("ascii")
        elif binary_encoding == "hex":
            encoded = raw.hex()
        else:
            raise ConfigError("binary_encoding must be 'base64' or 'hex'")
        record = {
            "type": "binary",
            "encoding": binary_encoding,
            "content": encoded,
            "size_bytes": len(raw),
            "preview_hex": raw[:preview_bytes].hex(),
            "content_type": content_type or "application/octet-stream",
        }
        metadata["content_length"] = len(raw)
        return {"records": [record], "metadata": metadata, "content_type": content_type}

    def _extract_records(self, payload: Any, record_path: Optional[str]) -> List[dict]:
        if record_path:
            payload = self._extract_path(payload, record_path)
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            if isinstance(payload.get("items"), list):
                return [item if isinstance(item, dict) else {"value": item} for item in payload["items"]]
            if isinstance(payload.get("data"), list):
                return [item if isinstance(item, dict) else {"value": item} for item in payload["data"]]
            if isinstance(payload.get("value"), list):
                return [item if isinstance(item, dict) else {"value": item} for item in payload["value"]]
            return [payload]
        return [{"value": payload}]

    def _extract_metadata(self, payload: Any, metadata_path: Optional[str]) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(payload, dict):
            for key in ["total", "total_count", "count", "next", "next_cursor", "has_more", "page", "limit", "offset"]:
                if key in payload:
                    metadata[key] = payload[key]
        if metadata_path:
            try:
                metadata["extracted"] = self._extract_path(payload, metadata_path)
            except KeyError:
                metadata["extracted"] = None
        return metadata

    def _merge_pagination(self, query: Dict[str, Any]) -> Dict[str, Any]:
        pagination = {}
        pagination.update(self._coerce_optional_mapping(self.client.get("pagination"), field="config.pagination") or {})
        pagination.update(self._coerce_optional_mapping(query.get("pagination"), field="query.pagination") or {})
        pagination.setdefault("strategy", "none")
        pagination.setdefault("max_pages", 1)
        pagination["max_pages"] = self._coerce_int(pagination.get("max_pages", 1), field="pagination.max_pages", minimum=1)
        return pagination

    def _next_request(
        self,
        current_request: Dict[str, Any],
        response: requests.Response,
        payload: Dict[str, Any],
        pagination: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        strategy = str(pagination.get("strategy", "none")).lower()
        if strategy == "none":
            return None

        next_request = dict(current_request)
        next_request["params"] = dict(current_request.get("params") or {})
        metadata = payload.get("metadata", {})
        records = payload.get("records", [])

        if pagination.get("stop_when_path"):
            try:
                body = response.json()
                if self._extract_path(body, str(pagination["stop_when_path"])):
                    return None
            except Exception:
                pass
        if metadata.get("has_more") is False:
            return None

        if strategy == "link_header":
            next_url = self._parse_link_header(response.headers.get("Link"))
            if not next_url:
                return None
            next_request["url"] = next_url
            next_request["params"] = None
            return next_request

        if strategy == "next_url":
            next_url_path = pagination.get("next_url_path", "next")
            try:
                body = response.json()
                next_url = self._extract_path(body, next_url_path)
            except Exception:
                next_url = metadata.get("next")
            if not next_url:
                return None
            next_request["url"] = self._build_url(str(next_url)) if not str(next_url).startswith(("http://", "https://")) else str(next_url)
            next_request["params"] = None
            return next_request

        if strategy == "cursor":
            cursor_path = pagination.get("cursor_path", "next_cursor")
            cursor_param = pagination.get("cursor_param", "cursor")
            try:
                body = response.json()
                cursor = self._extract_path(body, cursor_path)
            except Exception:
                cursor = metadata.get("next_cursor")
            if not cursor:
                return None
            next_request["params"][cursor_param] = cursor
            return next_request

        if strategy == "offset_limit":
            offset_param = pagination.get("offset_param", "offset")
            limit_param = pagination.get("limit_param", "limit")
            step = int(pagination.get("page_size") or next_request["params"].get(limit_param) or 100)
            current_offset = int(next_request["params"].get(offset_param, pagination.get("start_offset", 0)))
            if not records:
                return None
            if len(records) < step:
                return None
            next_request["params"][offset_param] = current_offset + step
            next_request["params"].setdefault(limit_param, step)
            return next_request

        if strategy == "page":
            page_param = pagination.get("page_param", "page")
            start_page = int(pagination.get("start_page", 1))
            current_page = int(next_request["params"].get(page_param, start_page))
            page_size = pagination.get("page_size")
            if not records:
                return None
            if page_size is not None and len(records) < int(page_size):
                return None
            next_request["params"][page_param] = current_page + 1
            if pagination.get("page_size_param") and pagination.get("page_size"):
                next_request["params"].setdefault(pagination["page_size_param"], pagination["page_size"])
            return next_request

        raise ConfigError(f"Unsupported pagination strategy: {strategy}")

    def _build_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(f"{self.client['base_url']}/", path.lstrip("/"))

    def _append_query(self, url: str, params: Dict[str, Any]) -> str:
        from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

        parsed = urlparse(url)
        merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in (params or {}).items():
            if value is not None:
                merged[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))

    def _validate_profiles(self, profiles: Any) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, ""):
            return {}
        if isinstance(profiles, str):
            profiles = self._coerce_mapping(profiles, field="profiles")
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed_fields = {
            "path", "endpoint", "method", "headers", "params", "json", "form", "data", "body", "body_base64",
            "timeout_seconds", "allow_redirects", "response_mode", "record_path", "metadata_path",
            "include_response_headers", "binary_encoding", "text_truncate_at", "binary_preview_bytes", "pagination",
        }
        validated: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown_fields = sorted(set(profile.keys()) - allowed_fields)
            if unknown_fields:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown_fields)}")
            validated[str(name)] = dict(profile)
        return validated

    def _api_key_query_value(self) -> str:
        api_key = self.config.get("api_key")
        api_key_prefix = str(self.config.get("api_key_prefix", ""))
        return f"{api_key_prefix}{api_key}" if api_key_prefix else str(api_key)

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

    def _deep_merge_dicts(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(base)
        for key, value in (override or {}).items():
            if isinstance(merged.get(key), dict) and isinstance(value, dict):
                merged[key] = self._deep_merge_dicts(merged[key], value)
            else:
                merged[key] = value
        return merged

    def _coerce_optional_mapping(self, value: Any, *, field: str) -> Optional[Dict[str, Any]]:
        if value in (None, ""):
            return None
        return self._coerce_mapping(value, field=field)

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

    def _is_textual(self, content_type: str) -> bool:
        return content_type.startswith("text/") or content_type in {
            "application/xml",
            "text/xml",
            "application/csv",
            "text/csv",
            "application/javascript",
            "application/x-www-form-urlencoded",
        }

    def _response_preview(self, response: requests.Response) -> str:
        content_type = response.headers.get("Content-Type", "")
        if self._is_textual(content_type) or self._looks_like_json(content_type, response.text):
            return response.text[:500]
        return response.content[:64].hex()

    def _parse_link_header(self, header_value: Optional[str]) -> Optional[str]:
        if not header_value:
            return None
        for part in header_value.split(","):
            section = part.strip()
            if 'rel="next"' in section and section.startswith("<"):
                return section[1:].split(">", 1)[0]
        return None

    def _discovery_items_from_payload(self, docs_path: str, response: requests.Response, payload: Dict[str, Any], source: Dict[str, Any]) -> List[Dict[str, Any]]:
        record = payload["records"][0] if payload.get("records") else {}
        item: Dict[str, Any] = {
            "type": "document",
            "path": docs_path,
            "status_code": response.status_code,
            "content_type": payload["content_type"],
            "metadata": payload["metadata"],
            "source": source,
        }
        if isinstance(record, dict):
            openapi = self._extract_openapi_summary(record)
            if openapi:
                item.update(openapi)
            else:
                item["records_preview"] = payload["records"][:3]
        else:
            item["records_preview"] = payload["records"][:3]
        return [item]

    def _extract_openapi_summary(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        version = payload.get("openapi") or payload.get("swagger")
        paths = payload.get("paths")
        if not version or not isinstance(paths, dict):
            return None
        supported_methods = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
        endpoints: List[Dict[str, Any]] = []
        for path, operations in paths.items():
            if not isinstance(operations, dict):
                continue
            methods = sorted(method.upper() for method in operations.keys() if str(method).lower() in supported_methods)
            if not methods:
                continue
            operation_ids = [
                details.get("operationId")
                for method, details in operations.items()
                if str(method).lower() in supported_methods and isinstance(details, dict) and details.get("operationId")
            ]
            endpoints.append({
                "path": path,
                "methods": methods,
                "operation_ids": operation_ids[:3],
            })
        security_schemes = payload.get("components", {}).get("securitySchemes", {}) if isinstance(payload.get("components"), dict) else {}
        return {
            "type": "openapi",
            "openapi_version": version,
            "title": payload.get("info", {}).get("title") if isinstance(payload.get("info"), dict) else None,
            "version": payload.get("info", {}).get("version") if isinstance(payload.get("info"), dict) else None,
            "endpoint_count": len(endpoints),
            "endpoints_preview": endpoints[:10],
            "auth_schemes": sorted(security_schemes.keys()),
        }

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        code = getattr(exc, "code", "exception")
        details = getattr(exc, "details", {}) if hasattr(exc, "details") else {}
        message = str(exc) or code
        if not details and isinstance(exc, requests.RequestException):
            response = getattr(exc, "response", None)
            details = {
                "request_exception": exc.__class__.__name__,
            }
            if response is not None:
                details.update(
                    {
                        "status_code": response.status_code,
                        "response_preview": self._response_preview(response),
                    }
                )
        return {"code": code, "message": message, "details": details}

    def _sanitize_headers(self, headers: Any) -> Dict[str, Any]:
        sanitized: Dict[str, Any] = {}
        for key, value in dict(headers or {}).items():
            key_str = str(key)
            lowered = key_str.lower()
            if lowered in self.REDACTED_HEADER_NAMES or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie")):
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
        if lowered in self.REDACTED_HEADER_NAMES or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password")):
            return "***" if value not in (None, "") else value
        return value

    def _resolve_nested_env_values(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_nested_env_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_nested_env_values(v) for v in value]
        return AuthManager.resolve_env(value)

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

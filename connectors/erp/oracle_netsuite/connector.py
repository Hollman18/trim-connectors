from __future__ import annotations

import base64
import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import requests
from oauthlib.oauth1 import Client as OAuth1Client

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


class OracleNetsuiteConnector(BaseConnector):
    connector_id = "oracle_netsuite"
    auth_type = "oauth2"
    category = "erp"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_LIMIT = 100
    MAX_LIMIT = 1000
    DEFAULT_MAX_PAGES = 10
    REDACTED_KEYS = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._auth_strategy: str = "oauth2"
        self._driver_name: str = "requests+oauthlib"

    def connect(self, config: dict) -> bool:
        try:
            resolved = self._resolve_nested_env_values(dict(config or {}))
            normalized = self._normalize_config(resolved)
            session = requests.Session()
            session.headers.update(
                {
                    "Accept": str(normalized.get("accept") or "application/json"),
                    "User-Agent": str(normalized.get("user_agent") or "trim-connectors-oracle-netsuite/1.0"),
                }
            )
            session.headers.update(self._coerce_mapping(normalized.get("headers"), field="headers"))
            session.verify = normalized["verify_tls"]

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
            self.config = normalized
            self._auth_strategy = auth["mode"]
            self.client = {
                "base_url": normalized["base_url"],
                "session": session,
                "auth": auth,
                "default_params": self._coerce_mapping(normalized.get("default_params"), field="default_params"),
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            self.source(
                host=normalized["base_url"],
                source_type="erp",
                vendor="oracle_netsuite",
                extra={
                    "account_id": normalized.get("account_id"),
                    "auth_mode": auth["mode"],
                },
            )
            log_event(
                "info",
                "oracle_netsuite.connect.success",
                connector=self.connector_id,
                base_url=normalized["base_url"],
                auth_mode=auth["mode"],
                driver=self._driver_name,
                verify_tls=session.verify,
                headers=self._sanitize_headers(session.headers),
            )
            self.connected = True
            return True
        except Exception as exc:
            log_event(
                "error",
                "oracle_netsuite.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(self._resolve_nested_env_values(dict(config or {}))),
            )
            self.connected = False
            self.config = {}
            self.client = None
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
        source = self._last_source or self.source(source_type="erp", vendor="oracle_netsuite")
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
                    {"mode": "dry_run", "request": self._preview_signed_request_spec(request_spec)},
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
                "oracle_netsuite.read.failed",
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
        source = self._last_source or self.source(source_type="erp", vendor="oracle_netsuite")
        try:
            self._ensure_connected()
            path = str(self.config.get("test_path") or "/services/rest/record/v1/metadata-catalog")
            request_spec = self._build_request_spec({
                "mode": "rest",
                "path": path,
                "method": self.config.get("test_method", "GET"),
                "response_mode": self.config.get("test_response_mode", "json"),
                "limit": 1,
            })
            response = self._request_once(request_spec)
            payload = self._normalize_response(response, request_spec)
            record = {
                "test": "connected",
                "auth_mode": self._auth_strategy,
                "status_code": response.status_code,
                "path": path,
                "content_type": payload["content_type"],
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
        source = self._last_source or self.source(source_type="erp", vendor="oracle_netsuite")
        try:
            items: List[dict] = []
            profiles = sorted(self._profiles().keys())
            if profiles:
                items.append(
                    {
                        "type": "profiles",
                        "available_profiles": profiles,
                        "source": source,
                    }
                )
            if not self.connected or not self.client:
                return items or [{"hint": "Connect first to inspect metadata catalog or record schemas."}]

            catalog_path = str(self.config.get("metadata_catalog_path") or "/services/rest/record/v1/metadata-catalog")
            request_spec = self._build_request_spec({"mode": "rest", "path": catalog_path, "method": "GET", "response_mode": "json"})
            response = self._request_once(request_spec)
            payload = self._normalize_response(response, request_spec)
            items.extend(self._discover_items_from_catalog(catalog_path, response, payload, source))

            record_types = self._configured_discover_record_types()
            for record_type in record_types:
                record_path = f"/services/rest/record/v1/metadata-catalog/{record_type}"
                schema_spec = self._build_request_spec({"mode": "rest", "path": record_path, "method": "GET", "response_mode": "json"})
                schema_response = self._request_once(schema_spec)
                schema_payload = self._normalize_response(schema_response, schema_spec)
                items.extend(self._discover_items_from_record_schema(record_type, record_path, schema_response, schema_payload, source))
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        account_id = str(normalized.get("account_id") or normalized.get("realm") or normalized.get("account") or "").strip()
        base_url = str(normalized.get("base_url") or normalized.get("host") or "").strip().rstrip("/")
        if not base_url:
            if not account_id:
                raise ConfigError("account_id/realm or base_url is required")
            base_url = f"https://{account_id}.suitetalk.api.netsuite.com"
        if not base_url.startswith(("https://", "http://")):
            raise ConfigError("base_url must start with http:// or https://")
        auth_mode = str(normalized.get("auth_mode") or normalized.get("authentication") or "oauth2").strip().lower()
        auth_mode_aliases = {
            "oauth": "oauth2",
            "bearer": "oauth2",
            "oauth1": "tba",
            "oauth1a": "tba",
            "token_based_auth": "tba",
        }
        auth_mode = auth_mode_aliases.get(auth_mode, auth_mode)
        if auth_mode not in {"oauth2", "tba"}:
            raise ConfigError("auth_mode must be 'oauth2' or 'tba'")

        normalized["account_id"] = account_id or self._account_id_from_base_url(base_url)
        normalized["base_url"] = base_url
        normalized["auth_mode"] = auth_mode
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1)
        normalized["suiteql_limit"] = self._coerce_int(normalized.get("suiteql_limit", self.DEFAULT_LIMIT), field="suiteql_limit", minimum=1, maximum=self.MAX_LIMIT)
        normalized["suiteql_max_pages"] = self._coerce_int(normalized.get("suiteql_max_pages", self.DEFAULT_MAX_PAGES), field="suiteql_max_pages", minimum=1)
        normalized["metadata_catalog_path"] = str(normalized.get("metadata_catalog_path") or "/services/rest/record/v1/metadata-catalog")
        normalized["query_path"] = str(normalized.get("query_path") or "/services/rest/query/v1/suiteql")
        normalized["record_api_path"] = str(normalized.get("record_api_path") or "/services/rest/record/v1")
        normalized["oauth2_token_url"] = str(normalized.get("oauth2_token_url") or normalized.get("token_url") or f"{base_url}/services/rest/auth/oauth2/v1/token")
        return normalized

    def _build_auth(self, config: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(config["auth_mode"])
        if mode == "oauth2":
            access_token = config.get("access_token") or config.get("token")
            token_details = {"source": "provided_token"}
            if not access_token:
                token_payload = self._fetch_oauth2_token(config)
                access_token = token_payload.get("access_token")
                if not access_token:
                    raise AuthError("OAuth 2.0 token response did not include access_token", details=token_payload)
                token_details = token_payload
            return {
                "mode": "oauth2",
                "access_token": str(access_token),
                "token_details": token_details,
            }

        consumer_key = config.get("consumer_key") or config.get("client_id")
        consumer_secret = config.get("consumer_secret") or config.get("client_secret")
        token_key = config.get("token_key") or config.get("access_token")
        token_secret = config.get("token_secret") or config.get("access_token_secret")
        realm = config.get("realm") or config.get("account_id")
        if not all([consumer_key, consumer_secret, token_key, token_secret, realm]):
            raise AuthError("consumer_key, consumer_secret, token_key, token_secret and realm/account_id are required for auth_mode=tba")
        client = OAuth1Client(
            client_key=str(consumer_key),
            client_secret=str(consumer_secret),
            resource_owner_key=str(token_key),
            resource_owner_secret=str(token_secret),
            signature_method="HMAC-SHA256",
            signature_type="AUTH_HEADER",
            realm=str(realm),
            decoding=None,
        )
        return {
            "mode": "tba",
            "oauth1_client": client,
            "realm": str(realm),
        }

    def _fetch_oauth2_token(self, config: Dict[str, Any]) -> Dict[str, Any]:
        client_id = config.get("client_id")
        client_secret = config.get("client_secret")
        token_url = config.get("oauth2_token_url")
        if not client_id or not client_secret or not token_url:
            raise AuthError("client_id, client_secret and oauth2_token_url/token_url are required for OAuth 2.0 token acquisition")

        token_headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {base64.b64encode(f'{client_id}:{client_secret}'.encode('utf-8')).decode('ascii')}",
        }
        token_headers.update(self._coerce_mapping(config.get("token_headers"), field="token_headers"))
        token_data = {
            "grant_type": str(config.get("grant_type") or "client_credentials"),
        }
        if config.get("scope") not in (None, ""):
            token_data["scope"] = config["scope"]
        token_data.update(self._coerce_mapping(config.get("token_data"), field="token_data"))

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
            raise AuthError("OAuth 2.0 token endpoint did not return JSON", details={"status_code": response.status_code}) from exc

    def _build_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        mode = self._resolve_mode(query)
        if mode == "suiteql":
            return self._build_suiteql_request_spec(query)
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
        elif "limit" not in params and query.get("record_id") in (None, "") and query.get("id") in (None, ""):
            params["limit"] = self._coerce_int(self.config.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        if query.get("offset") not in (None, ""):
            params["offset"] = self._coerce_int(query.get("offset"), field="offset", minimum=0)
        if query.get("expandSubResources") is not None:
            params["expandSubResources"] = "true" if self._coerce_bool(query.get("expandSubResources"), field="expandSubResources") else "false"
        if query.get("simpleEnumFormat") is not None:
            params["simpleEnumFormat"] = "true" if self._coerce_bool(query.get("simpleEnumFormat"), field="simpleEnumFormat") else "false"
        if query.get("q") not in (None, ""):
            params["q"] = query["q"]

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
        response_mode = str(query.get("response_mode", self.config.get("response_mode", "json"))).lower()
        if response_mode not in {"json", "text", "binary", "auto"}:
            raise ConfigError("response_mode must be one of: auto, json, text, binary")
        return {
            "mode": "rest",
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
            "max_pages": self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1),
        }

    def _build_suiteql_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base_headers = dict(self.client["session"].headers) if isinstance(self.client, dict) else {}
        headers = dict(base_headers)
        headers.update(self._coerce_mapping(query.get("headers"), field="query.headers"))
        headers.setdefault("Prefer", str(query.get("prefer") or self.config.get("suiteql_prefer") or "transient"))
        headers.setdefault("Content-Type", "application/json")
        sql = query.get("suiteql") or query.get("sql") or query.get("q")
        if not sql:
            raise ConfigError("suiteql/sql/q is required for SuiteQL reads")
        limit = self._coerce_int(query.get("limit", self.config.get("suiteql_limit", self.DEFAULT_LIMIT)), field="limit", minimum=1, maximum=self.MAX_LIMIT)
        offset = self._coerce_int(query.get("offset", 0), field="offset", minimum=0)
        timeout = self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001)
        params = dict(self.client.get("default_params", {})) if isinstance(self.client, dict) else {}
        params.update(self._coerce_mapping(query.get("params"), field="query.params"))
        params["limit"] = limit
        params["offset"] = offset
        return {
            "mode": "suiteql",
            "method": "POST",
            "url": self._build_url(self.config.get("query_path") or "/services/rest/query/v1/suiteql"),
            "params": params,
            "headers": headers,
            "json": {"q": str(sql)},
            "data": None,
            "timeout": timeout,
            "response_mode": "json",
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", self.config.get("include_response_headers", False)), field="include_response_headers"),
            "text_truncate_at": self._coerce_int(query.get("text_truncate_at", self.config.get("text_truncate_at", 20000)), field="text_truncate_at", minimum=1),
            "binary_preview_bytes": self._coerce_int(query.get("binary_preview_bytes", self.config.get("binary_preview_bytes", 256)), field="binary_preview_bytes", minimum=0),
            "max_pages": self._coerce_int(query.get("max_pages", self.config.get("suiteql_max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1),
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
            "method": request_spec["method"],
            "url": request_spec["url"],
            "pages_fetched": pages_fetched,
            "page_summaries": page_summaries,
            "record_count": len(records),
            "request": self._preview_signed_request_spec(request_spec),
        }
        if page_summaries:
            metadata["status_code"] = page_summaries[-1]["status_code"]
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
        limit = int(params.get("limit") or self.DEFAULT_LIMIT)
        offset = int(params.get("offset") or 0)
        next_request = dict(current_request)
        params["offset"] = offset + limit
        next_request["params"] = params
        return next_request

    def _request_once(self, request_spec: Dict[str, Any]) -> requests.Response:
        session: requests.Session = self.client["session"]
        method = request_spec["method"]
        url = self._append_query(request_spec["url"], request_spec.get("params") or {})
        body = None
        headers = dict(request_spec.get("headers") or {})
        if request_spec.get("json") is not None:
            body = json.dumps(request_spec["json"])
        elif request_spec.get("data") is not None:
            body = request_spec["data"] if isinstance(request_spec["data"], (str, bytes)) else json.dumps(request_spec["data"])
        signed_url, signed_headers, signed_body = self._sign_request(url, method, headers, body)

        def _do_request():
            response = session.request(
                method,
                signed_url,
                headers=signed_headers,
                data=signed_body,
                timeout=request_spec["timeout"],
            )
            self._raise_for_status(response, method, signed_url)
            return response

        log_event(
            "info",
            "oracle_netsuite.request",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=signed_url,
            headers=self._sanitize_headers(signed_headers),
        )
        response, meta = self.with_retry(_do_request)
        log_event(
            "info",
            "oracle_netsuite.response",
            connector=self.connector_id,
            mode=request_spec.get("mode"),
            method=method,
            url=response.url,
            status_code=response.status_code,
            elapsed_seconds=meta["elapsed_seconds"],
            attempts=meta["attempts"],
        )
        return response

    def _sign_request(self, url: str, method: str, headers: Dict[str, Any], body: Any) -> tuple[str, Dict[str, Any], Any]:
        auth = (self.client or {}).get("auth", {}) if isinstance(self.client, dict) else {}
        mode = auth.get("mode")
        outgoing_headers = dict(headers)
        if mode == "oauth2":
            outgoing_headers["Authorization"] = f"Bearer {auth['access_token']}"
            return url, outgoing_headers, body
        if mode == "tba":
            signed_url, signed_headers, signed_body = auth["oauth1_client"].sign(
                url,
                http_method=method,
                body=body,
                headers=outgoing_headers,
            )
            return signed_url, dict(signed_headers or {}), signed_body
        raise AuthError("Unsupported authentication mode")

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
            return self._normalize_response(response, {**request_spec, "response_mode": "text"})
        try:
            body = response.json()
        except Exception as exc:
            raise ReadError("Response was expected to be JSON but could not be parsed", details={"url": response.url, "content_type": content_type}) from exc
        records = self._extract_records(body, request_spec.get("record_path"))
        metadata.update(self._extract_metadata(body))
        return {"records": records, "metadata": metadata, "content_type": content_type}

    def _extract_records(self, body: Any, record_path: Optional[str]) -> List[dict]:
        payload = body
        if record_path:
            payload = self._extract_path(body, str(record_path))
        elif isinstance(body, dict):
            if isinstance(body.get("items"), list):
                payload = body["items"]
            elif isinstance(body.get("value"), list):
                payload = body["value"]
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _extract_metadata(self, body: Any) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(body, dict):
            for key in ["count", "offset", "totalResults", "hasMore"]:
                if key in body:
                    metadata[self._snake_case(key)] = body[key]
            links = body.get("links")
            if isinstance(links, list):
                metadata["links"] = links
                next_link = self._link_href(links, "next")
                if next_link:
                    metadata["next_link"] = next_link
        return metadata

    def _discover_items_from_catalog(self, path: str, response: requests.Response, payload: Dict[str, Any], source: Dict[str, Any]) -> List[dict]:
        records = payload.get("records", [])
        preview = []
        names = []
        for item in records[:25]:
            if isinstance(item, dict):
                preview.append(item)
                name = item.get("name") or item.get("id") or item.get("title")
                if name:
                    names.append(name)
        return [{
            "type": "metadata_catalog",
            "path": path,
            "status_code": response.status_code,
            "record_count_preview": len(preview),
            "record_types_preview": names[:25],
            "records_preview": preview[:10],
            "source": source,
        }]

    def _discover_items_from_record_schema(self, record_type: str, path: str, response: requests.Response, payload: Dict[str, Any], source: Dict[str, Any]) -> List[dict]:
        record = payload["records"][0] if payload.get("records") else {}
        properties = {}
        if isinstance(record, dict):
            if isinstance(record.get("properties"), dict):
                properties = record["properties"]
            elif isinstance(record.get("definitions"), dict):
                properties = record["definitions"]
        return [{
            "type": "record_schema",
            "record_type": record_type,
            "path": path,
            "status_code": response.status_code,
            "field_count_preview": len(properties),
            "fields_preview": sorted(list(properties.keys()))[:50],
            "source": source,
        }]

    def _resolve_mode(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("mode") or query.get("operation") or "").strip().lower()
        if explicit in {"suiteql", "sql", "query"}:
            return "suiteql"
        if explicit in {"rest", "record", "records", "metadata"}:
            return "rest"
        if any(query.get(key) not in (None, "") for key in ("suiteql", "sql")):
            return "suiteql"
        return "rest"

    def _resolve_rest_path(self, query: Dict[str, Any]) -> str:
        if query.get("path"):
            return str(query["path"])
        if query.get("endpoint"):
            return str(query["endpoint"])
        if query.get("record_type") or query.get("type"):
            record_type = str(query.get("record_type") or query.get("type")).strip("/")
            record_id = query.get("record_id") or query.get("id") or query.get("key")
            path = f"{self.config.get('record_api_path', '/services/rest/record/v1').rstrip('/')}/{record_type}"
            if record_id not in (None, ""):
                path = f"{path}/{record_id}"
            return path
        return str(self.config.get("metadata_catalog_path") or "/services/rest/record/v1/metadata-catalog")

    def _build_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(f"{self.config['base_url'].rstrip('/')}/", path.lstrip("/"))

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
            "mode", "operation", "path", "endpoint", "record_type", "type", "record_id", "id", "key",
            "method", "params", "headers", "limit", "offset", "q", "suiteql", "sql", "json", "body",
            "timeout_seconds", "response_mode", "record_path", "include_response_headers", "max_pages",
            "expandSubResources", "simpleEnumFormat", "prefer",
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

    def _configured_discover_record_types(self) -> List[str]:
        raw = self.config.get("discover_record_types")
        if raw in (None, ""):
            return []
        if isinstance(raw, str):
            return [item.strip() for item in raw.split(",") if item.strip()]
        if isinstance(raw, list):
            return [str(item).strip() for item in raw if str(item).strip()]
        raise ConfigError("discover_record_types must be a comma-separated string or list")

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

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

    def _response_preview(self, response: requests.Response) -> str:
        content_type = response.headers.get("Content-Type", "")
        if self._looks_like_json(content_type, response.text) or content_type.startswith("text/"):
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
            if lowered in self.REDACTED_KEYS or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password")):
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
        if any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie", "password")):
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

    def _account_id_from_base_url(self, base_url: str) -> str:
        netloc = urlparse(base_url).netloc
        if not netloc:
            return ""
        return netloc.split(".", 1)[0]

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

    def _preview_signed_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        preview = dict(request_spec)
        url = self._append_query(preview["url"], preview.get("params") or {})
        body = None
        if preview.get("json") is not None:
            body = json.dumps(preview["json"])
        elif preview.get("data") is not None:
            body = preview["data"] if isinstance(preview["data"], (str, bytes)) else json.dumps(preview["data"])
        signed_url, signed_headers, _signed_body = self._sign_request(url, preview["method"], dict(preview.get("headers") or {}), body)
        preview["url"] = signed_url
        preview["params"] = None
        preview["headers"] = self._sanitize_headers(signed_headers)
        if preview.get("json") and isinstance(preview["json"], dict) and preview["mode"] == "suiteql":
            preview["json"] = {"q": preview["json"].get("q")}
        return preview

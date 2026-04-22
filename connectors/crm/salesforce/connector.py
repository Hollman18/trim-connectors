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


class SalesforceConnector(BaseConnector):
    connector_id = "salesforce"
    auth_type = "oauth2"
    category = "crm"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_API_VERSION = "v61.0"
    DEFAULT_LIMIT = 100
    MAX_LIMIT = 2000
    DEFAULT_MAX_PAGES = 10
    REDACTED_HEADERS = {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
    }
    SOQL_BLOCKLIST = (
        " insert ",
        " update ",
        " delete ",
        " upsert ",
        " merge ",
        " undelete ",
        " create ",
        " alter ",
        " drop ",
        " truncate ",
    )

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
                    "Accept": "application/json",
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
                "instance_url": auth_payload["instance_url"].rstrip("/"),
                "token_response": auth_payload.get("token_response", {}),
                "identity_url": auth_payload.get("identity_url"),
                "auth_mode": auth_payload["auth_mode"],
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            self.source(
                host=self.client["instance_url"],
                source_type="crm",
                vendor="salesforce",
                extra={
                    "auth_mode": self._auth_mode,
                    "api_version": self.config["api_version"],
                    "login_host": self.config["login_host"],
                },
            )

            self.connected = True
            if not normalized.get("dry_run", False) and self._coerce_bool(normalized.get("connect_preflight", True), field="connect_preflight"):
                self._preflight_connection()
            log_event(
                "info",
                "salesforce.connect.success",
                connector=self.connector_id,
                instance_url=self.client["instance_url"],
                auth_mode=self._auth_mode,
                api_version=self.config["api_version"],
                headers=self._sanitize_headers(session.headers),
            )
            return True
        except Exception as exc:
            classified = self._classify_exception(exc)
            self._last_connect_error = self._error_payload(classified)
            log_event(
                "error",
                "salesforce.connect.failed",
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
        source = self._last_source or self.source(source_type="crm", vendor="salesforce")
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
                "salesforce.read.failed",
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
        source = self._last_source or self.source(source_type="crm", vendor="salesforce")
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
                        "instance_url": self.client["instance_url"],
                    }],
                    {"api_version": self.config["api_version"]},
                    time.time() - start,
                )

            response = self._request_json("GET", self._api_url("/limits"), operation="test")
            records = [{
                "test": "connected",
                "auth_mode": self._auth_mode,
                "instance_url": self.client["instance_url"],
                "api_version": self.config["api_version"],
                "limit_categories_preview": sorted(list(response.keys()))[:10] if isinstance(response, dict) else [],
            }]
            metadata = {"request_url": self._api_url("/limits")}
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
        source = self._last_source or self.source(source_type="crm", vendor="salesforce")
        items: List[dict] = []
        profiles = sorted(self._profiles().keys())
        if profiles:
            items.append({"type": "profiles", "available_profiles": profiles, "source": source})
        if not self.connected or not self.client:
            return items or [{"hint": "Connect first to inspect sObjects, object describe and API limits."}]
        if self.config.get("dry_run", False):
            items.extend(
                [
                    {
                        "type": "capabilities",
                        "source": source,
                        "supports": ["query", "sobject", "describe", "limits"],
                        "notes": [
                            "query uses REST /query or /queryAll with read-only SOQL",
                            "discover uses /sobjects and optional /sobjects/{Object}/describe",
                        ],
                    },
                    {
                        "type": "sobjects_preview",
                        "source": source,
                        "count": 3,
                        "sobjects": [
                            {"name": "Account", "label": "Account", "queryable": True},
                            {"name": "Contact", "label": "Contact", "queryable": True},
                            {"name": "Case", "label": "Case", "queryable": True},
                        ],
                    },
                ]
            )
            return items
        try:
            global_describe = self._request_json("GET", self._api_url("/sobjects"), operation="discover_global")
            sobjects = global_describe.get("sobjects", []) if isinstance(global_describe, dict) else []
            items.append(
                {
                    "type": "sobjects_preview",
                    "source": source,
                    "count": len(sobjects),
                    "sobjects": [
                        {
                            "name": item.get("name"),
                            "label": item.get("label"),
                            "queryable": item.get("queryable"),
                            "retrieveable": item.get("retrieveable"),
                            "custom": item.get("custom"),
                        }
                        for item in sobjects[:50]
                        if isinstance(item, dict)
                    ],
                }
            )

            discover_objects = self._normalize_string_list(self.config.get("discover_objects"))
            for object_name in discover_objects[:10]:
                describe = self._request_json("GET", self._api_url(f"/sobjects/{object_name}/describe"), operation="discover_describe")
                fields = describe.get("fields", []) if isinstance(describe, dict) else []
                items.append(
                    {
                        "type": "object_describe",
                        "source": source,
                        "object": object_name,
                        "field_count": len(fields),
                        "fields_preview": [
                            {
                                "name": field.get("name"),
                                "label": field.get("label"),
                                "type": field.get("type"),
                                "nillable": field.get("nillable"),
                                "filterable": field.get("filterable"),
                            }
                            for field in fields[:50]
                            if isinstance(field, dict)
                        ],
                    }
                )
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(self._classify_exception(exc)))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config)
        inferred_auth_mode = normalized.get("auth_mode") or normalized.get("authentication") or normalized.get("mode")
        if not inferred_auth_mode:
            if normalized.get("access_token"):
                inferred_auth_mode = "access_token"
            elif normalized.get("refresh_token"):
                inferred_auth_mode = "refresh_token"
            elif normalized.get("username") and normalized.get("password"):
                inferred_auth_mode = "username_password"
            else:
                inferred_auth_mode = "access_token"
        auth_mode = str(inferred_auth_mode).strip().lower()
        aliases = {
            "bearer": "access_token",
            "token": "access_token",
            "oauth2": "access_token" if normalized.get("access_token") else "username_password",
            "username_password_flow": "username_password",
            "password": "username_password",
            "refresh": "refresh_token",
            "client_credentials": "client_credentials",
            "oauth2_client_credentials": "client_credentials",
        }
        auth_mode = aliases.get(auth_mode, auth_mode)
        if auth_mode not in {"access_token", "username_password", "refresh_token", "client_credentials"}:
            raise ConfigError("auth_mode must be one of: access_token, username_password, refresh_token, client_credentials")

        normalized["auth_mode"] = auth_mode
        normalized["api_version"] = self._normalize_api_version(normalized.get("api_version") or self.DEFAULT_API_VERSION)
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1, maximum=300)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["default_limit"] = self._coerce_int(normalized.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages", self.DEFAULT_MAX_PAGES), field="max_pages", minimum=1, maximum=100)
        normalized["user_agent"] = str(normalized.get("user_agent") or "trim-salesforce-connector/2.0")
        normalized["query_all"] = self._coerce_bool(normalized.get("query_all", False), field="query_all")
        normalized["connect_preflight"] = self._coerce_bool(normalized.get("connect_preflight", True), field="connect_preflight")

        instance_url = str(normalized.get("instance_url") or normalized.get("base_url") or "").strip().rstrip("/")
        login_host = str(normalized.get("login_host") or normalized.get("domain") or "login.salesforce.com").strip().rstrip("/")
        if login_host.startswith(("https://", "http://")):
            login_url = login_host
            login_host = urlparse(login_host).netloc or login_host
        else:
            login_url = f"https://{login_host}"
        normalized["login_host"] = login_host
        normalized["login_url"] = login_url.rstrip("/")

        if instance_url and not instance_url.startswith(("https://", "http://")):
            raise ConfigError("instance_url/base_url must start with https:// or http://")
        normalized["instance_url"] = instance_url.rstrip("/") if instance_url else ""
        normalized["token_url"] = str(normalized.get("token_url") or f"{normalized['login_url']}/services/oauth2/token").strip()

        if not normalized.get("dry_run", False):
            if auth_mode == "access_token":
                if not normalized.get("access_token"):
                    raise ConfigError("access_token is required for auth_mode=access_token")
                if not normalized["instance_url"]:
                    raise ConfigError("instance_url/base_url is required for auth_mode=access_token")
            elif auth_mode == "username_password":
                self.require(normalized, ["client_id", "client_secret", "username", "password"])
            elif auth_mode == "refresh_token":
                self.require(normalized, ["client_id", "client_secret", "refresh_token"])
            elif auth_mode == "client_credentials":
                self.require(normalized, ["client_id", "client_secret"])

        return normalized

    def _authenticate(self, config: Dict[str, Any]) -> Dict[str, Any]:
        if config.get("dry_run", False):
            return {
                "access_token": str(config.get("access_token") or "dry-run-token"),
                "instance_url": str(config.get("instance_url") or "https://example.my.salesforce.com"),
                "identity_url": config.get("identity_url"),
                "auth_mode": config["auth_mode"],
                "token_response": {"mode": "dry_run"},
            }

        auth_mode = config["auth_mode"]
        if auth_mode == "access_token":
            return {
                "access_token": str(config["access_token"]),
                "instance_url": str(config["instance_url"]),
                "identity_url": config.get("identity_url"),
                "auth_mode": auth_mode,
                "token_response": {"source": "provided_token"},
            }

        token_data: Dict[str, Any]
        if auth_mode == "username_password":
            token_data = {
                "grant_type": "password",
                "client_id": str(config["client_id"]),
                "client_secret": str(config["client_secret"]),
                "username": str(config["username"]),
                "password": f"{config['password']}{config.get('security_token') or ''}",
            }
            if config.get("scope") not in (None, ""):
                token_data["scope"] = config["scope"]
        elif auth_mode == "refresh_token":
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
        instance_url = response.get("instance_url") or config.get("instance_url")
        if not access_token:
            raise AuthError("Salesforce token response did not include access_token", details=self._sanitize_for_log(response))
        if not instance_url:
            raise AuthError("Salesforce token response did not include instance_url; provide instance_url in config", details=self._sanitize_for_log(response))
        return {
            "access_token": str(access_token),
            "instance_url": str(instance_url),
            "identity_url": response.get("id"),
            "auth_mode": auth_mode,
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
            raise AuthError("Salesforce token endpoint did not return JSON", details={"status_code": response.status_code, "url": response.url}) from exc
        if not isinstance(payload, dict):
            raise AuthError("Salesforce token response must be a JSON object", details={"status_code": response.status_code, "url": response.url})
        return payload

    def _preflight_connection(self) -> None:
        versions = self._request_json("GET", urljoin(f"{self.client['instance_url'].rstrip('/')}/", "/services/data/"), operation="connect_preflight")
        if not isinstance(versions, list):
            raise ReadError("Salesforce versions endpoint returned unexpected payload", details={"payload_type": type(versions).__name__})

    def _build_request_spec(self, query: Dict[str, Any], *, mode: str, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        if mode == "query":
            soql = str(query.get("soql") or query.get("sql") or self.config.get("default_soql") or "SELECT Id, Name FROM Account LIMIT 1").strip()
            self._validate_soql(soql)
            params = {"q": soql}
            endpoint = "/queryAll" if self._coerce_bool(query.get("query_all", self.config.get("query_all", False)), field="query_all") else "/query"
            return {"mode": mode, "method": "GET", "url": self._api_url(endpoint), "params": params, "headers": {}}
        if mode == "sobject":
            object_name = str(query.get("object") or query.get("sobject") or "").strip()
            if not object_name:
                raise ConfigError("object/sobject is required for sobject reads")
            record_id = query.get("id") or query.get("record_id")
            if record_id not in (None, ""):
                endpoint = f"/sobjects/{object_name}/{record_id}"
            else:
                endpoint = f"/sobjects/{object_name}"
            params = self._coerce_mapping(query.get("params"), field="params")
            fields = query.get("fields")
            if isinstance(fields, list) and fields:
                params["fields"] = ",".join(str(item) for item in fields)
            limit = query.get("limit")
            if limit not in (None, "") and record_id in (None, ""):
                params["limit"] = self._coerce_int(limit, field="limit", minimum=1, maximum=self.MAX_LIMIT)
            elif record_id in (None, "") and "limit" not in params:
                params["limit"] = self._coerce_int(self.config.get("default_limit", self.DEFAULT_LIMIT), field="default_limit", minimum=1, maximum=self.MAX_LIMIT)
            return {"mode": mode, "method": "GET", "url": self._api_url(endpoint), "params": params, "headers": {}}
        if mode == "describe":
            object_name = str(query.get("object") or query.get("sobject") or "").strip()
            if object_name:
                endpoint = f"/sobjects/{object_name}/describe"
            else:
                endpoint = "/sobjects"
            return {"mode": mode, "method": "GET", "url": self._api_url(endpoint), "params": {}, "headers": {}}
        if mode == "limits":
            return {"mode": mode, "method": "GET", "url": self._api_url("/limits"), "params": {}, "headers": {}}
        raise ConfigError(f"Unsupported read mode: {mode}")

    def _execute_request(self, mode: str, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        if mode == "query":
            return self._execute_query(request_spec, query)
        payload = self._request_json(request_spec["method"], request_spec["url"], operation=mode, params=request_spec.get("params"))
        request_url = self._append_query(request_spec["url"], request_spec.get("params") or {})
        if mode == "sobject":
            raw_records = payload if isinstance(payload, list) else [payload]
            records: List[dict] = []
            drop_attributes = self._coerce_bool(query.get("drop_attributes", True), field="drop_attributes")
            for record in raw_records:
                if isinstance(record, dict) and drop_attributes:
                    record = {k: v for k, v in record.items() if k != "attributes"}
                records.append(record if isinstance(record, dict) else {"value": record})
            metadata = {
                "operation": mode,
                "request_url": request_url,
                "object": query.get("object") or query.get("sobject"),
                "record_id": query.get("id") or query.get("record_id"),
                "record_count": len(records),
                "scope": "record" if query.get("id") or query.get("record_id") else "collection",
            }
            return records, metadata
        if mode == "describe":
            if isinstance(payload, dict) and isinstance(payload.get("sobjects"), list):
                records = payload["sobjects"]
                metadata = {"operation": mode, "scope": "global", "count": len(records), "request_url": request_url}
                return records, metadata
            fields = payload.get("fields", []) if isinstance(payload, dict) else []
            metadata = {
                "operation": mode,
                "scope": "object",
                "object": query.get("object") or query.get("sobject"),
                "field_count": len(fields),
                "request_url": request_url,
            }
            return fields if isinstance(fields, list) else [payload], metadata
        records = [payload] if isinstance(payload, dict) else payload
        return records, {"operation": mode, "request_url": request_url, "record_count": len(records)}

    def _execute_query(self, request_spec: Dict[str, Any], query: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        pages_fetched = 0
        visited_urls: List[str] = []
        total_size: Optional[int] = None
        done = False
        current_url = request_spec["url"]
        current_params = dict(request_spec.get("params") or {})
        max_pages = self._coerce_int(query.get("max_pages", self.config.get("max_pages", self.DEFAULT_MAX_PAGES)), field="max_pages", minimum=1, maximum=100)

        while current_url and pages_fetched < max_pages:
            payload = self._request_json("GET", current_url, operation="query", params=current_params)
            pages_fetched += 1
            visited_urls.append(self._append_query(current_url, current_params))
            page_records = payload.get("records", []) if isinstance(payload, dict) else []
            for record in page_records:
                if isinstance(record, dict) and self._coerce_bool(query.get("drop_attributes", True), field="drop_attributes"):
                    record = {k: v for k, v in record.items() if k != "attributes"}
                records.append(record)
            if isinstance(payload, dict):
                total_size = payload.get("totalSize", total_size)
                done = bool(payload.get("done", False))
                next_records_url = payload.get("nextRecordsUrl")
            else:
                next_records_url = None
                done = True
            if next_records_url:
                current_url = urljoin(f"{self.client['instance_url'].rstrip('/')}/", str(next_records_url).lstrip("/"))
                current_params = {}
            else:
                current_url = None
                current_params = {}

        metadata = {
            "operation": "query",
            "soql": request_spec["params"]["q"],
            "pages_fetched": pages_fetched,
            "record_count": len(records),
            "visited_urls": visited_urls,
            "done": done,
            "total_size": total_size,
            "query_all": request_spec["url"].endswith("/queryAll"),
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
            "salesforce.request",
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
            raise ReadError("Salesforce response was not valid JSON", details={"status_code": response.status_code, "url": response.url}) from exc
        log_event(
            "info",
            "salesforce.response",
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
                retry_after = headers.get("Retry-After") or headers.get("Sforce-Limit-Info")
            details["retry_after"] = retry_after
            raise RateLimitError(f"{operation} failed with HTTP 429", details=details)
        if status in {408, 425, 500, 502, 503, 504}:
            raise TransientConnectionError(f"{operation} failed with HTTP {status}", details=details)
        if 400 <= status < 500:
            raise PermanentConnectionError(f"{operation} failed with HTTP {status}", details=details)
        raise ReadError(f"{operation} failed with unexpected HTTP {status}", details=details)

    def _api_url(self, path: str) -> str:
        self._ensure_connected()
        return urljoin(f"{self.client['instance_url'].rstrip('/')}/", f"services/data/{self.config['api_version'].strip('/')}/{path.lstrip('/')}" )

    def _resolve_read_mode(self, query: Dict[str, Any]) -> str:
        explicit = str(query.get("mode") or query.get("operation") or "").strip().lower()
        if explicit in {"query", "soql"}:
            return "query"
        if explicit in {"sobject", "object", "record"}:
            return "sobject"
        if explicit in {"describe", "metadata"}:
            return "describe"
        if explicit in {"limits", "limit"}:
            return "limits"
        if any(query.get(key) not in (None, "") for key in ("soql", "sql")):
            return "query"
        if any(query.get(key) not in (None, "") for key in ("object", "sobject")):
            if self._coerce_bool(query.get("describe", False), field="describe"):
                return "describe"
            return "sobject"
        return "query"

    def _dry_run_records(self, query: Dict[str, Any], mode: str, request_spec: Dict[str, Any]) -> List[dict]:
        if mode == "query":
            return [{"Id": "001000000000001AAA", "Name": "Demo Account", "_preview": {"soql": request_spec["params"]["q"]}}]
        if mode == "sobject":
            object_name = query.get("object") or query.get("sobject") or "Account"
            if query.get("id") or query.get("record_id"):
                return [{"Id": query.get("id") or query.get("record_id"), "attributes": {"type": object_name}, "Name": f"Demo {object_name}"}]
            return [{"Id": "001000000000001AAA", "attributes": {"type": object_name}, "Name": f"Demo {object_name}"}]
        if mode == "describe":
            if query.get("object") or query.get("sobject"):
                return [
                    {"name": "Id", "label": "Record ID", "type": "id", "filterable": True},
                    {"name": "Name", "label": "Name", "type": "string", "filterable": True},
                ]
            return [
                {"name": "Account", "label": "Account", "queryable": True},
                {"name": "Contact", "label": "Contact", "queryable": True},
            ]
        return [{"DailyApiRequests": {"Max": 100000, "Remaining": 99999}}]

    def _validate_soql(self, soql: str) -> None:
        normalized = f" {soql.strip().lower()} "
        if not normalized.strip():
            raise ConfigError("soql cannot be empty")
        if ";" in soql:
            raise ConfigError("SOQL must be a single statement without semicolons")
        if "--" in soql or "/*" in soql or "*/" in soql:
            raise ConfigError("SOQL comments are not allowed")
        if not normalized.lstrip().startswith(" select") and not normalized.lstrip().startswith("select"):
            raise ConfigError("Only read-only SELECT SOQL is allowed")
        if any(token in normalized for token in self.SOQL_BLOCKLIST):
            raise ConfigError("Mutating SOQL/SOSL statements are not allowed")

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
            "mode", "operation", "soql", "sql", "query_all", "drop_attributes", "max_pages",
            "object", "sobject", "id", "record_id", "fields", "params", "describe", "limit",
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

    def _normalize_api_version(self, value: Any) -> str:
        version = str(value or self.DEFAULT_API_VERSION).strip().lower()
        if not version.startswith("v") or "." not in version:
            raise ConfigError("api_version must look like v61.0")
        return version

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

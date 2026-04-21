from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin

import requests

from core.base_connector import BaseConnector
from core.errors import (
    AuthError,
    ConfigError,
    DiscoverError,
    PermanentConnectionError,
    RateLimitError,
    TransientConnectionError,
)
from core.logging import log_event


class AzureIotHubConnector(BaseConnector):
    connector_id = "azure_iot_hub"
    auth_type = "credentials"
    category = "iot"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_API_VERSION = "2021-04-12"
    DEFAULT_TOKEN_TTL_SECONDS = 3600
    DEFAULT_QUERY_PAGE_SIZE = 100
    DEFAULT_DISCOVER_QUERY = "SELECT TOP 10 deviceId, connectionState, status, lastActivityTime FROM devices"
    REDACTED_HEADERS = {"authorization", "proxy-authorization", "cookie", "set-cookie"}

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self.auth_mode: str = ""

    def connect(self, config: dict) -> bool:
        try:
            resolved = self._resolve_nested_env_values(dict(config or {}))
            normalized = self._normalize_config(resolved)

            session = requests.Session()
            session.verify = normalized["verify_tls"]
            session.headers.update(
                {
                    "Accept": "application/json",
                    "Content-Type": "application/json; charset=utf-8",
                    "User-Agent": normalized.get("user_agent") or "trim-connectors-azure-iot-hub/1.0",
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

            self.config = normalized
            self.auth_mode = normalized["auth_mode"]
            self.client = {
                "base_url": normalized["base_url"],
                "host": normalized["host"],
                "session": session,
                "profiles": self._validate_profiles(normalized.get("profiles")),
                "api_version": normalized["api_version"],
                "token": None,
                "token_expiry": 0,
            }
            self.source(
                host=normalized["host"],
                source_type="iot_hub",
                vendor="microsoft",
                extra={
                    "service": "azure_iot_hub",
                    "auth_mode": normalized["auth_mode"],
                    "api_version": normalized["api_version"],
                },
            )
            log_event(
                "info",
                "azure_iot_hub.connect.success",
                connector=self.connector_id,
                host=normalized["host"],
                auth_mode=normalized["auth_mode"],
                api_version=normalized["api_version"],
                driver="requests",
                verify_tls=session.verify,
                headers=self._sanitize_headers(session.headers),
            )
            self.connected = True
            return True
        except Exception as exc:
            log_event(
                "error",
                "azure_iot_hub.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(self._resolve_nested_env_values(dict(config or {}))),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self.auth_mode = ""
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
        self.auth_mode = ""
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="iot_hub", vendor="microsoft")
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
                    {"mode": "dry_run", "request": self._public_request_spec(request_spec)},
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective_query)
            payload = self._execute_request(request_spec)
            if effective_query.get("profile"):
                payload["metadata"]["profile"] = effective_query["profile"]
            return self.ok(source, "raw", payload["records"], payload["metadata"], time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "azure_iot_hub.read.failed",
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
        source = self._last_source or self.source(source_type="iot_hub", vendor="microsoft")
        try:
            self._ensure_connected()
            if self._coerce_bool(self.config.get("dry_run", False), field="dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "mode": "dry_run",
                        "host": self.client["host"],
                        "auth_mode": self.auth_mode,
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            test_mode = str(self.config.get("test_mode") or "service_statistics").strip().lower()
            payload = self._execute_request(self._build_request_spec({
                "mode": test_mode,
                "device_id": self.config.get("test_device_id"),
                "query": self.config.get("test_query"),
                "top": self.config.get("test_top"),
                "max_pages": 1,
                "page_size": self.config.get("test_page_size"),
            }))
            record = {
                "test": "connected",
                "mode": test_mode,
                "host": self.client["host"],
                "auth_mode": self.auth_mode,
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
        source = self._last_source or self.source(source_type="iot_hub", vendor="microsoft")
        try:
            items: List[dict] = []
            profiles = sorted((self.client or {}).get("profiles", {}).keys()) if isinstance(self.client, dict) else []
            if profiles:
                items.append({
                    "type": "profiles",
                    "available_profiles": profiles,
                    "note": "Profiles encapsulate common Azure IoT Hub query/read operations.",
                    "source": source,
                })
            items.append({
                "type": "capabilities",
                "supported_modes": [
                    "twins_query",
                    "devices_list",
                    "device_identity",
                    "device_twin",
                    "service_statistics",
                    "raw_request",
                ],
                "api_version": (self.client or {}).get("api_version") if isinstance(self.client, dict) else self.config.get("api_version", self.DEFAULT_API_VERSION),
                "source": source,
            })
            if not self.connected or not self.client:
                items.append({
                    "type": "limitations",
                    "note": "Connect first to validate the hub and optionally fetch service statistics or sample twin queries.",
                    "source": source,
                })
                return items

            if self._coerce_bool(self.config.get("discover_include_service_stats", True), field="discover_include_service_stats"):
                stats = self._execute_request(self._build_request_spec({"mode": "service_statistics"}))
                items.append({
                    "type": "service_statistics",
                    "record_count": len(stats["records"]),
                    "records": stats["records"],
                    "metadata": stats["metadata"],
                    "source": source,
                })
            if self._coerce_bool(self.config.get("discover_include_query_preview", False), field="discover_include_query_preview"):
                query_payload = self._execute_request(self._build_request_spec({
                    "mode": "twins_query",
                    "query": self.config.get("discover_query") or self.DEFAULT_DISCOVER_QUERY,
                    "page_size": self.config.get("discover_page_size", 10),
                    "max_pages": 1,
                }))
                items.append({
                    "type": "query_preview",
                    "query": self.config.get("discover_query") or self.DEFAULT_DISCOVER_QUERY,
                    "record_count": len(query_payload["records"]),
                    "records_preview": query_payload["records"][:10],
                    "metadata": query_payload["metadata"],
                    "source": source,
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profiles = (self.client or {}).get("profiles", {}) if isinstance(self.client, dict) else {}
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = self._deep_merge_dicts(dict(profile), effective)
        merged["profile"] = profile_name
        return merged

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(config or {})
        connection = self._parse_connection_string(normalized.get("connection_string")) if normalized.get("connection_string") else {}
        for key, value in connection.items():
            normalized.setdefault(key, value)

        host = str(normalized.get("host") or normalized.get("hostname") or normalized.get("HostName") or "").strip()
        if not host:
            raise ConfigError("Azure IoT Hub requires host or connection_string")
        if host.startswith(("http://", "https://")):
            base_url = host.rstrip("/")
            host = base_url.split("://", 1)[1].rstrip("/")
        else:
            base_url = f"https://{host}"
        if ".azure-devices.net" not in host:
            raise ConfigError("host must be an Azure IoT Hub FQDN such as <hub>.azure-devices.net")

        auth_mode = str(normalized.get("auth_mode") or ("connection_string" if normalized.get("connection_string") else "shared_access_key")).strip().lower()
        if auth_mode not in {"connection_string", "shared_access_key", "sas_token"}:
            raise ConfigError("auth_mode must be one of: connection_string, shared_access_key, sas_token")

        if auth_mode in {"connection_string", "shared_access_key"}:
            if not normalized.get("shared_access_key_name"):
                raise AuthError("shared_access_key_name is required for connection_string/shared_access_key auth")
            if not normalized.get("shared_access_key"):
                raise AuthError("shared_access_key is required for connection_string/shared_access_key auth")
        if auth_mode == "sas_token" and not normalized.get("sas_token"):
            raise AuthError("sas_token is required when auth_mode=sas_token")

        normalized["host"] = host
        normalized["base_url"] = base_url
        normalized["auth_mode"] = auth_mode
        normalized["api_version"] = str(normalized.get("api_version") or self.DEFAULT_API_VERSION)
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["token_ttl_seconds"] = self._coerce_int(
            normalized.get("token_ttl_seconds", self.DEFAULT_TOKEN_TTL_SECONDS),
            field="token_ttl_seconds",
            minimum=60,
        )
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

    def _build_request_spec(self, query: Dict[str, Any], allow_unconnected: bool = False) -> Dict[str, Any]:
        mode = str(query.get("mode") or query.get("operation") or "twins_query").strip().lower()
        if allow_unconnected:
            base_url = self._preview_base_url(query)
            api_version = str(query.get("api_version") or self.config.get("api_version") or self.DEFAULT_API_VERSION)
        else:
            self._ensure_connected()
            base_url = self.client["base_url"]
            api_version = str(query.get("api_version") or self.client["api_version"])

        request_spec: Dict[str, Any] = {
            "mode": mode,
            "api_version": api_version,
        }

        if mode == "twins_query":
            query_text = str(query.get("query") or "SELECT * FROM devices")
            request_spec.update({
                "method": "POST",
                "path": "/devices/query",
                "url": self._build_url(base_url, "/devices/query", api_version),
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
                "json": {"query": query_text},
                "query_text": query_text,
                "page_size": self._coerce_int(query.get("page_size", self.DEFAULT_QUERY_PAGE_SIZE), field="page_size", minimum=1),
                "max_pages": self._coerce_int(query.get("max_pages", 1), field="max_pages", minimum=1),
            })
            return request_spec

        if mode == "devices_list":
            top = self._coerce_int(query.get("top", 100), field="top", minimum=1)
            request_spec.update({
                "method": "GET",
                "path": "/devices",
                "url": self._build_url(base_url, "/devices", api_version, {"top": top}),
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
                "top": top,
                "max_pages": self._coerce_int(query.get("max_pages", 1), field="max_pages", minimum=1),
            })
            return request_spec

        if mode == "device_identity":
            device_id = str(query.get("device_id") or "").strip()
            if not device_id:
                raise ConfigError("device_id is required for mode=device_identity")
            path = f"/devices/{quote(device_id, safe='')}"
            request_spec.update({
                "method": "GET",
                "path": path,
                "url": self._build_url(base_url, path, api_version),
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
                "device_id": device_id,
            })
            return request_spec

        if mode == "device_twin":
            device_id = str(query.get("device_id") or "").strip()
            if not device_id:
                raise ConfigError("device_id is required for mode=device_twin")
            path = f"/twins/{quote(device_id, safe='')}"
            request_spec.update({
                "method": "GET",
                "path": path,
                "url": self._build_url(base_url, path, api_version),
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
                "device_id": device_id,
            })
            return request_spec

        if mode == "service_statistics":
            request_spec.update({
                "method": "GET",
                "path": "/statistics/service",
                "url": self._build_url(base_url, "/statistics/service", api_version),
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
            })
            return request_spec

        if mode == "raw_request":
            path = str(query.get("path") or "").strip()
            if not path:
                raise ConfigError("path is required for mode=raw_request")
            method = str(query.get("method") or "GET").upper()
            request_spec.update({
                "method": method,
                "path": path,
                "url": self._build_url(base_url, path, api_version, self._coerce_optional_mapping(query.get("params"), field="params")),
                "headers": self._coerce_mapping(query.get("headers"), field="headers"),
                "json": query.get("json"),
                "max_pages": self._coerce_int(query.get("max_pages", 1), field="max_pages", minimum=1),
            })
            return request_spec

        raise ConfigError(f"Unsupported Azure IoT Hub mode: {mode}")

    def _execute_request(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        mode = request_spec["mode"]
        if mode == "twins_query":
            return self._execute_twins_query(request_spec)
        if mode == "devices_list":
            return self._execute_devices_list(request_spec)
        response = self._request_once(request_spec)
        response_payload = self._parse_json_response(response)
        metadata = {
            "mode": mode,
            "path": request_spec.get("path"),
            "method": request_spec["method"],
            "status_code": response.status_code,
            "api_version": request_spec["api_version"],
        }
        if mode == "service_statistics":
            records = [response_payload]
        else:
            records = [response_payload]
        return {"records": records, "metadata": metadata}

    def _execute_twins_query(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        records: List[dict] = []
        continuation: Optional[str] = None
        pages = 0
        last_status = None
        while pages < request_spec["max_pages"]:
            headers = dict(request_spec.get("headers") or {})
            headers["x-ms-max-item-count"] = str(request_spec["page_size"])
            if continuation:
                headers["x-ms-continuation"] = continuation
            response = self._request_once({**request_spec, "headers": headers})
            last_status = response.status_code
            payload = self._parse_json_response(response)
            page_records = payload if isinstance(payload, list) else [payload]
            records.extend(page_records)
            pages += 1
            continuation = response.headers.get("x-ms-continuation") or None
            if not continuation:
                break
        return {
            "records": records,
            "metadata": {
                "mode": "twins_query",
                "query": request_spec["query_text"],
                "pages_fetched": pages,
                "page_size": request_spec["page_size"],
                "continuation_token_present": bool(continuation),
                "status_code": last_status,
                "api_version": request_spec["api_version"],
            },
        }

    def _execute_devices_list(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        records: List[dict] = []
        continuation: Optional[str] = None
        pages = 0
        last_status = None
        while pages < request_spec["max_pages"]:
            headers = dict(request_spec.get("headers") or {})
            if continuation:
                headers["x-ms-continuation"] = continuation
            response = self._request_once({**request_spec, "headers": headers})
            last_status = response.status_code
            payload = self._parse_json_response(response)
            page_records = payload if isinstance(payload, list) else [payload]
            records.extend(page_records)
            pages += 1
            continuation = response.headers.get("x-ms-continuation") or None
            if not continuation:
                break
        return {
            "records": records,
            "metadata": {
                "mode": "devices_list",
                "top": request_spec["top"],
                "pages_fetched": pages,
                "continuation_token_present": bool(continuation),
                "status_code": last_status,
                "api_version": request_spec["api_version"],
            },
        }

    def _request_once(self, request_spec: Dict[str, Any]):
        def do_request():
            session = self.client["session"]
            headers = dict(session.headers)
            headers.update(request_spec.get("headers") or {})
            headers["Authorization"] = self._authorization_header()
            response = session.request(
                request_spec["method"],
                request_spec["url"],
                headers=headers,
                json=request_spec.get("json"),
                timeout=self.timeout_seconds,
            )
            self._raise_for_http_error(response, request_spec)
            return response

        response, _retry_meta = self.with_retry(do_request)
        return response

    def _authorization_header(self) -> str:
        self._ensure_connected()
        if self.auth_mode == "sas_token":
            token = str(self.config["sas_token"]).strip()
            if not token.lower().startswith("sharedaccesssignature "):
                token = f"SharedAccessSignature {token}"
            return token

        now = int(time.time())
        cached = (self.client or {}).get("token") if isinstance(self.client, dict) else None
        expiry = int((self.client or {}).get("token_expiry") or 0) if isinstance(self.client, dict) else 0
        if cached and expiry - now > 60:
            return cached

        uri = self.config["host"].lower()
        expiry = now + int(self.config["token_ttl_seconds"])
        encoded_uri = quote(uri, safe="")
        to_sign = f"{encoded_uri}\n{expiry}".encode("utf-8")
        key = base64.b64decode(self.config["shared_access_key"])
        signature = quote(base64.b64encode(hmac.new(key, to_sign, hashlib.sha256).digest()).decode("utf-8"), safe="")
        token = f"SharedAccessSignature sr={encoded_uri}&sig={signature}&se={expiry}&skn={quote(str(self.config['shared_access_key_name']), safe='')}"
        if isinstance(self.client, dict):
            self.client["token"] = token
            self.client["token_expiry"] = expiry
        return token

    def _parse_json_response(self, response) -> Any:
        try:
            return response.json()
        except Exception as exc:
            raise PermanentConnectionError(
                "Azure IoT Hub response was not valid JSON",
                details={
                    "status_code": response.status_code,
                    "content_type": response.headers.get("Content-Type"),
                    "body_preview": (response.text or "")[:500],
                },
            ) from exc

    def _raise_for_http_error(self, response, request_spec: Dict[str, Any]) -> None:
        if 200 <= response.status_code < 300:
            return
        details = {
            "status_code": response.status_code,
            "reason": getattr(response, "reason", ""),
            "path": request_spec.get("path"),
            "mode": request_spec.get("mode"),
            "retry_after": response.headers.get("Retry-After"),
            "body_preview": (response.text or "")[:1000],
        }
        if response.status_code in {401, 403}:
            raise AuthError("Azure IoT Hub authentication or authorization failed", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError("Azure IoT Hub resource not found", details=details)
        if response.status_code == 429:
            raise RateLimitError("Azure IoT Hub rate limit exceeded", details=details)
        if response.status_code in {408, 409, 412, 500, 502, 503, 504}:
            raise TransientConnectionError("Azure IoT Hub transient HTTP error", details=details)
        raise PermanentConnectionError("Azure IoT Hub request failed", details=details)

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if hasattr(exc, "code"):
            return {
                "code": getattr(exc, "code", "connector_error"),
                "message": str(exc) or getattr(exc, "code", "connector_error"),
                "details": getattr(exc, "details", {}) or {},
            }
        message = str(exc) or exc.__class__.__name__
        lowered = message.lower()
        if any(marker in lowered for marker in ["timed out", "timeout", "temporarily unavailable", "connection aborted", "connection reset", "502", "503", "504"]):
            code = "transient_connection_error"
        else:
            code = "connection_error"
        return {"code": code, "message": message, "details": {}}

    def _build_url(self, base_url: str, path: str, api_version: str, params: Optional[Dict[str, Any]] = None) -> str:
        path = path if path.startswith("/") else f"/{path}"
        merged = {"api-version": api_version}
        if params:
            for key, value in params.items():
                if value is not None:
                    merged[key] = value
        query = "&".join(f"{quote(str(k), safe='')}={quote(str(v), safe='')}" for k, v in merged.items())
        return f"{urljoin(base_url.rstrip('/') + '/', path.lstrip('/'))}?{query}"

    def _preview_base_url(self, query: Dict[str, Any]) -> str:
        host = str(query.get("host") or self.config.get("host") or "preview.azure-devices.net").strip()
        if host.startswith(("http://", "https://")):
            return host.rstrip("/")
        return f"https://{host}"

    def _parse_connection_string(self, value: Any) -> Dict[str, str]:
        if not value:
            return {}
        raw = str(value).strip()
        parts: Dict[str, str] = {}
        for chunk in raw.split(";"):
            if not chunk or "=" not in chunk:
                continue
            key, item_value = chunk.split("=", 1)
            parts[key.strip()] = item_value.strip()
        return {
            "host": parts.get("HostName") or parts.get("host"),
            "shared_access_key_name": parts.get("SharedAccessKeyName") or parts.get("shared_access_key_name"),
            "shared_access_key": parts.get("SharedAccessKey") or parts.get("shared_access_key"),
        }

    def _resolve_nested_env_values(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_nested_env_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_nested_env_values(v) for v in value]
        if isinstance(value, str) and value.startswith("env:"):
            import os

            return os.getenv(value.split(":", 1)[1])
        return value

    def _ensure_connected(self) -> None:
        if not self.connected or not isinstance(self.client, dict) or not self.client.get("session"):
            raise ConfigError("Connector is not connected")

    def _sanitize_headers(self, headers: Dict[str, Any]) -> Dict[str, Any]:
        sanitized = {}
        for key, value in dict(headers or {}).items():
            sanitized[key] = "***" if str(key).lower() in self.REDACTED_HEADERS and value else value
        return sanitized

    def _public_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            "mode": request_spec.get("mode"),
            "method": request_spec.get("method"),
            "path": request_spec.get("path"),
            "url": request_spec.get("url"),
            "headers": self._sanitize_headers(request_spec.get("headers") or {}),
            "json": request_spec.get("json"),
            "api_version": request_spec.get("api_version"),
        }
        if request_spec.get("page_size") is not None:
            payload["page_size"] = request_spec.get("page_size")
        if request_spec.get("max_pages") is not None:
            payload["max_pages"] = request_spec.get("max_pages")
        return payload

    def _sanitize_for_log(self, value: Any) -> Any:
        if isinstance(value, dict):
            sanitized = {}
            for key, item in value.items():
                if str(key).lower() in {
                    "authorization",
                    "shared_access_key",
                    "sas_token",
                    "connection_string",
                    "password",
                    "token",
                    "access_token",
                    "client_secret",
                } and item:
                    sanitized[key] = "***"
                else:
                    sanitized[key] = self._sanitize_for_log(item)
            return sanitized
        if isinstance(value, list):
            return [self._sanitize_for_log(v) for v in value]
        return value

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError("profiles must be a mapping")
        normalized: Dict[str, Dict[str, Any]] = {}
        for name, payload in value.items():
            if not isinstance(payload, dict):
                raise ConfigError(f"profile {name} must be a mapping")
            normalized[str(name)] = dict(payload)
        return normalized

    def _deep_merge_dicts(self, left: Dict[str, Any], right: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(left)
        for key, value in right.items():
            if isinstance(merged.get(key), dict) and isinstance(value, dict):
                merged[key] = self._deep_merge_dicts(dict(merged[key]), value)
            else:
                merged[key] = value
        return merged

    def _coerce_mapping(self, value: Any, *, field: str) -> Dict[str, Any]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError(f"{field} must be a mapping")
        return dict(value)

    def _coerce_optional_mapping(self, value: Any, *, field: str) -> Optional[Dict[str, Any]]:
        if value in (None, ""):
            return None
        return self._coerce_mapping(value, field=field)

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "y", "on"}:
                return True
            if normalized in {"0", "false", "no", "n", "off"}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None) -> int:
        try:
            coerced = int(value)
        except Exception as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and coerced < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return coerced

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            coerced = float(value)
        except Exception as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and coerced < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return coerced

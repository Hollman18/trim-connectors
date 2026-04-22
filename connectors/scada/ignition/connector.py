from __future__ import annotations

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


class IgnitionConnector(BaseConnector):
    connector_id = "ignition"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_GATEWAY_HEALTH_PATH = "/StatusPing"
    DEFAULT_WEBDEV_RESOURCE_PATH = "/system/webdev/{project}"
    DEFAULT_WEBDEV_API_PREFIX = "/api/v1"
    DEFAULT_READ_PATH = "/tags/read"
    DEFAULT_BROWSE_PATH = "/tags/browse"
    DEFAULT_HISTORY_PATH = "/tags/history"
    DEFAULT_WEBDEV_HEALTH_PATH = "/health"
    VALID_AUTH_MODES = {"none", "basic", "bearer", "session"}
    VALID_OPERATIONS = {"current", "history", "request"}
    DEFAULT_RECORD_PATHS = [
        "results",
        "records",
        "data.results",
        "data.records",
        "data.tags",
        "tags",
        "items",
        "data.items",
        "rows",
        "data.rows",
        "history.rows",
    ]
    SIMPLE_METADATA_KEYS = {
        "provider",
        "gateway",
        "project",
        "status",
        "quality",
        "continuation_point",
        "continuationPoint",
        "hasMore",
        "available",
        "queryId",
        "query_id",
        "executionTimeMs",
        "execution_time_ms",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            session = requests.Session()
            session.headers.update(normalized["headers"])
            session.verify = normalized["verify_tls"]
            session.auth = normalized["requests_auth"]
            if normalized["bearer_token"]:
                session.headers["Authorization"] = f"Bearer {normalized['bearer_token']}"

            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.base_delay_seconds = normalized["retry_base_delay_seconds"]
            self.retry_policy.backoff_multiplier = normalized["retry_backoff_multiplier"]
            self.retry_policy.max_delay_seconds = normalized["retry_max_delay_seconds"]

            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "gateway_health_url": normalized["gateway_health_url"],
                "healthcheck_url": normalized["healthcheck_url"],
                "read_url": normalized["read_url"],
                "browse_url": normalized["browse_url"],
                "history_url": normalized["history_url"],
                "verify_tls": normalized["verify_tls"],
            }
            self.config = normalized
            source = self.source(
                host=normalized["base_url"],
                source_type="scada",
                vendor="inductive_automation",
                extra={
                    "gateway_health_url": normalized["gateway_health_url"],
                    "project": normalized.get("project") or None,
                    "integration_mode": normalized["integration_mode"],
                },
            )
            log_event(
                "info",
                "ignition.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )
            self.connected = True
            if normalized.get("dry_run"):
                return True
            if normalized.get("preflight_on_connect", True):
                response = self._request_once(
                    "GET",
                    normalized["gateway_health_url"],
                    allowed_statuses={200, 204},
                    operation="connect_preflight",
                )
                log_event(
                    "info",
                    "ignition.connect.preflight_ok",
                    connector=self.connector_id,
                    status_code=response.status_code,
                    url=normalized["gateway_health_url"],
                )
            return True
        except Exception as exc:
            log_event(
                "error",
                "ignition.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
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
        source = self._last_source or self.source(source_type="scada", vendor="inductive_automation")
        try:
            effective = self._normalize_query(query)
            if effective.get("dry_run"):
                request_spec = self._build_request_spec(effective, allow_unconnected=True)
                metadata = {
                    "mode": "dry_run",
                    "operation": effective["operation"],
                    "request": self._public_request_spec(request_spec),
                }
                if effective["operation"] == "history":
                    metadata["historian_query"] = {
                        "paths": effective.get("paths", []),
                        "start_date": effective.get("start_date"),
                        "end_date": effective.get("end_date"),
                        "aggregation_mode": effective.get("aggregation_mode"),
                        "return_size": effective.get("return_size"),
                    }
                return self.ok(
                    source,
                    "raw",
                    [{
                        "operation": effective["operation"],
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    metadata,
                    time.time() - start,
                )

            self._ensure_connected()
            request_spec = self._build_request_spec(effective)
            response = self._request_once(
                request_spec["method"],
                request_spec["url"],
                params=request_spec.get("params"),
                headers=request_spec.get("headers"),
                json_body=request_spec.get("json"),
                data=request_spec.get("data"),
                operation=effective["operation"],
            )
            payload = self._normalize_response(response)
            records = self._records_from_payload(payload, effective)
            metadata = {
                "operation": effective["operation"],
                "status_code": response.status_code,
                "content_type": response.headers.get("Content-Type", ""),
                "request": self._public_request_spec(request_spec),
                "record_count": len(records),
                "requested_path_count": len(effective.get("paths", [])),
                "requested_paths_preview": list(effective.get("paths", []))[:10],
            }
            if isinstance(payload, dict):
                metadata.update(self._collect_metadata(payload, exclude_paths={"results", "records", "rows", "tags", "items", "data"}))
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "ignition.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_for_log(dict(query or {})),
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
        source = self._last_source or self.source(source_type="scada", vendor="inductive_automation")
        try:
            self._ensure_connected()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "gateway_health_url": self.client["gateway_health_url"],
                        "healthcheck_url": self.client["healthcheck_url"],
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            gateway_response = self._request_once(
                "GET",
                self.client["gateway_health_url"],
                allowed_statuses={200, 204},
                operation="gateway_health",
            )
            record: Dict[str, Any] = {
                "test": "connected",
                "gateway_status_code": gateway_response.status_code,
                "gateway_health_url": self.client["gateway_health_url"],
                "integration_mode": self.config.get("integration_mode"),
                "configured_endpoints": {
                    "read_url": self.client.get("read_url"),
                    "browse_url": self.client.get("browse_url"),
                    "history_url": self.client.get("history_url"),
                    "healthcheck_url": self.client.get("healthcheck_url"),
                },
            }
            metadata: Dict[str, Any] = {
                "integration_mode": self.config.get("integration_mode"),
                "preflight_summary": {
                    "gateway_status_code": gateway_response.status_code,
                    "healthcheck_configured": bool(self.client.get("healthcheck_url")),
                    "browse_configured": bool(self.client.get("browse_url")),
                    "history_configured": bool(self.client.get("history_url")),
                },
            }

            health_url = self.client.get("healthcheck_url")
            if health_url:
                health_response = self._request_once(
                    self.config.get("healthcheck_method", "GET"),
                    health_url,
                    params=self.config.get("healthcheck_params"),
                    headers=self.config.get("healthcheck_headers"),
                    allowed_statuses={200, 204},
                    operation="healthcheck",
                )
                record["healthcheck_status_code"] = health_response.status_code
                record["healthcheck_url"] = health_url
                health_payload = self._normalize_response(health_response)
                sample = self._records_from_payload(health_payload, {"operation": "request", "response_mode": "auto", "record_path": self.config.get("healthcheck_record_path")})
                if sample:
                    record["healthcheck_sample"] = sample[0]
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
        source = self._last_source or self.source(source_type="scada", vendor="inductive_automation")
        items: List[dict] = []
        if self.config:
            items.append({
                "type": "configuration",
                "source": source,
                "integration_mode": self.config.get("integration_mode"),
                "base_url": self.config.get("base_url"),
                "gateway_health_url": self.config.get("gateway_health_url"),
                "healthcheck_url": self.config.get("healthcheck_url"),
                "read_url": self.config.get("read_url"),
                "browse_url": self.config.get("browse_url"),
                "history_url": self.config.get("history_url"),
                "endpoint_summary": {
                    "gateway_health": bool(self.config.get("gateway_health_url")),
                    "healthcheck": bool(self.config.get("healthcheck_url")),
                    "read": bool(self.config.get("read_url")),
                    "browse": bool(self.config.get("browse_url")),
                    "history": bool(self.config.get("history_url")),
                },
                "notes": [
                    "Ignition does not expose a universal remote tag REST API out of the box.",
                    "External reads/browse/history usually require a Web Dev project or another custom HTTP endpoint on the gateway.",
                ],
            })
        if not self.connected or not self.client:
            return items or [{"hint": "Connect first to inspect Ignition browse endpoints."}]
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run",
                "source": source,
                "available_operations": ["current", "history", "request"],
                "hint": "Disable dry_run and expose browse/read/history endpoints from Web Dev to validate live discovery.",
            })
            return items
        if not self.client.get("browse_url"):
            items.append({
                "type": "limitations",
                "source": source,
                "note": "No browse_url configured; discovery can only report configuration-level guidance.",
            })
            return items
        try:
            query = {
                "operation": "request",
                "method": self.config.get("browse_method", "POST"),
                "path": self.client["browse_url"],
                "json": self._build_browse_payload({
                    "path": self.config.get("discover_root_path", self.config.get("browse_root_path")),
                    "filter": self.config.get("discover_filter") or self.config.get("browse_filter"),
                    "recursive": self.config.get("discover_recursive"),
                    "max_results": self.config.get("discover_max_results"),
                }),
                "record_path": self.config.get("browse_record_path"),
            }
            request_spec = self._build_request_spec(query)
            response = self._request_once(
                request_spec["method"],
                request_spec["url"],
                params=request_spec.get("params"),
                headers=request_spec.get("headers"),
                json_body=request_spec.get("json"),
                data=request_spec.get("data"),
                operation="discover",
            )
            payload = self._normalize_response(response)
            nodes = self._records_from_payload(payload, {"operation": "request", "record_path": self.config.get("browse_record_path")})
            items.append({
                "type": "browse",
                "source": source,
                "browse_url": self.client["browse_url"],
                "node_count": len(nodes),
                "root_path": self.config.get("discover_root_path", self.config.get("browse_root_path")),
                "nodes": nodes[: int(self.config.get("discover_preview_limit", 50))],
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["integration_mode"] = str(normalized.get("integration_mode") or ("webdev" if normalized.get("project") else "custom_http")).lower()
        if normalized["integration_mode"] not in {"webdev", "custom_http"}:
            raise ConfigError("integration_mode must be webdev or custom_http")

        normalized["base_url"] = self._build_base_url(normalized)
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 5.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["preflight_on_connect"] = self._coerce_bool(normalized.get("preflight_on_connect", True), field="preflight_on_connect")
        normalized["auth_mode"] = str(normalized.get("auth_mode", "basic" if normalized.get("username") else "none")).lower()
        if normalized["auth_mode"] not in self.VALID_AUTH_MODES:
            raise ConfigError("auth_mode must be one of none, basic, bearer, session")

        headers = self._coerce_mapping(normalized.get("headers"), field="headers")
        if normalized.get("user_agent"):
            headers.setdefault("User-Agent", str(normalized["user_agent"]))
        headers.setdefault("Accept", "application/json, text/plain;q=0.9, */*;q=0.8")
        normalized["headers"] = headers

        requests_auth = None
        bearer_token = None
        if normalized["auth_mode"] == "basic":
            self.require(normalized, ["username", "password"])
            requests_auth = (str(normalized["username"]), str(normalized["password"]))
        elif normalized["auth_mode"] == "bearer":
            token = normalized.get("access_token") or normalized.get("token")
            if not token:
                raise ConfigError("access_token or token is required when auth_mode=bearer")
            bearer_token = str(token)
        elif normalized["auth_mode"] == "session":
            session_cookie = normalized.get("session_cookie") or normalized.get("cookie")
            if not session_cookie:
                raise ConfigError("session_cookie or cookie is required when auth_mode=session")
            normalized["headers"]["Cookie"] = str(session_cookie)

        normalized["requests_auth"] = requests_auth
        normalized["bearer_token"] = bearer_token

        gateway_health_path = str(normalized.get("gateway_health_path", self.DEFAULT_GATEWAY_HEALTH_PATH))
        normalized["gateway_health_url"] = self._absolute_url(normalized["base_url"], gateway_health_path)

        normalized["project"] = self._optional_string(normalized.get("project"))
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
        api_prefix = str(normalized.get("webdev_api_prefix", self.DEFAULT_WEBDEV_API_PREFIX if normalized["integration_mode"] == "webdev" else ""))
        normalized["webdev_api_prefix"] = api_prefix

        read_path = normalized.get("read_path") or self.DEFAULT_READ_PATH
        browse_path = normalized.get("browse_path") or self.DEFAULT_BROWSE_PATH
        history_path = normalized.get("history_path") or self.DEFAULT_HISTORY_PATH
        healthcheck_path = normalized.get("healthcheck_path")
        if normalized["integration_mode"] == "webdev" and healthcheck_path in (None, ""):
            healthcheck_path = self.DEFAULT_WEBDEV_HEALTH_PATH

        normalized["read_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, api_prefix, read_path)
        normalized["browse_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, api_prefix, browse_path)
        normalized["history_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, api_prefix, history_path)
        normalized["healthcheck_url"] = self._resolve_endpoint_url(normalized["base_url"], resource_path, api_prefix, healthcheck_path) if healthcheck_path not in (None, "") else None

        normalized["read_method"] = str(normalized.get("read_method", "POST")).upper()
        normalized["browse_method"] = str(normalized.get("browse_method", "POST")).upper()
        normalized["history_method"] = str(normalized.get("history_method", "POST")).upper()
        normalized["healthcheck_method"] = str(normalized.get("healthcheck_method", "GET")).upper()
        for field_name in ["read_method", "browse_method", "history_method", "healthcheck_method"]:
            if normalized[field_name] not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"}:
                raise ConfigError(f"{field_name} must be a standard HTTP method")

        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        operation = str(effective.get("operation") or effective.get("mode") or "current").lower()
        if operation not in self.VALID_OPERATIONS:
            raise ConfigError("operation must be one of current, history, request")
        effective["operation"] = operation
        if operation in {"current", "history"}:
            paths = effective.get("paths")
            if paths is None and effective.get("path") is not None:
                paths = [effective.get("path")]
            if paths is None and effective.get("tag_path") is not None:
                paths = [effective.get("tag_path")]
            if paths is None and operation == "current":
                raise ConfigError("paths, path or tag_path is required for current reads")
            if paths is not None:
                if not isinstance(paths, list):
                    raise ConfigError("paths must be a list")
                normalized_paths = [str(item).strip() for item in paths if str(item).strip()]
                if not normalized_paths:
                    raise ConfigError("paths must contain at least one non-empty tag path")
                effective["paths"] = normalized_paths
        if operation == "history":
            if not effective.get("start_date") and not effective.get("range_hours") and not effective.get("range_minutes") and not effective.get("range_seconds"):
                raise ConfigError("history reads require start_date/end_date or a relative range such as range_hours")
        if effective.get("params") is not None and not isinstance(effective.get("params"), dict):
            raise ConfigError("params must be a dictionary")
        if effective.get("headers") is not None and not isinstance(effective.get("headers"), dict):
            raise ConfigError("headers must be a dictionary")
        if effective.get("json") is not None and effective.get("data") is not None:
            raise ConfigError("json and data cannot both be provided")
        return effective

    def _build_request_spec(self, query: Dict[str, Any], allow_unconnected: bool = False) -> Dict[str, Any]:
        operation = query["operation"]
        if not allow_unconnected:
            self._ensure_connected()
        if operation == "request":
            path = query.get("path") or self.config.get("read_url")
            if not path:
                raise ConfigError("path is required for operation=request")
            url = path if str(path).startswith(("http://", "https://")) else self._absolute_url(self.config["base_url"], str(path))
            return {
                "method": str(query.get("method", "GET")).upper(),
                "url": url,
                "params": self._coerce_optional_mapping(query.get("params"), field="params"),
                "headers": self._coerce_optional_mapping(query.get("headers"), field="headers"),
                "json": query.get("json"),
                "data": query.get("data"),
            }
        if operation == "current":
            payload = self._build_current_payload(query)
            return {
                "method": str(query.get("method", self.config.get("read_method", "POST"))).upper(),
                "url": self.client["read_url"] if self.client else self.config["read_url"],
                "params": self._coerce_optional_mapping(query.get("params"), field="params"),
                "headers": self._coerce_optional_mapping(query.get("headers"), field="headers"),
                "json": payload,
                "data": None,
            }
        payload = self._build_history_payload(query)
        return {
            "method": str(query.get("method", self.config.get("history_method", "POST"))).upper(),
            "url": self.client["history_url"] if self.client else self.config["history_url"],
            "params": self._coerce_optional_mapping(query.get("params"), field="params"),
            "headers": self._coerce_optional_mapping(query.get("headers"), field="headers"),
            "json": payload,
            "data": None,
        }

    def _build_current_payload(self, query: Dict[str, Any]) -> Dict[str, Any]:
        payload = {"paths": list(query.get("paths", []))}
        for key in [
            "include_quality",
            "include_timestamp",
            "include_properties",
            "provider",
            "timeout_ms",
        ]:
            if key in query:
                payload[key] = query[key]
        custom_payload = self._coerce_optional_mapping(query.get("payload"), field="payload")
        if custom_payload:
            payload.update(custom_payload)
        return payload

    def _build_history_payload(self, query: Dict[str, Any]) -> Dict[str, Any]:
        payload = {"paths": list(query.get("paths", []))}
        for key in [
            "start_date",
            "end_date",
            "return_size",
            "aggregation_mode",
            "return_format",
            "column_names",
            "interval_hours",
            "interval_minutes",
            "interval_seconds",
            "range_hours",
            "range_minutes",
            "range_seconds",
            "aggregation_modes",
            "include_bounding_values",
            "validate_sc_exec",
            "no_interpolation",
            "ignore_bad_quality",
            "timeout_ms",
        ]:
            if key in query:
                payload[key] = query[key]
        custom_payload = self._coerce_optional_mapping(query.get("payload"), field="payload")
        if custom_payload:
            payload.update(custom_payload)
        return payload

    def _build_browse_payload(self, query: Dict[str, Any]) -> Dict[str, Any]:
        payload: Dict[str, Any] = {}
        if query.get("path") is not None:
            payload["path"] = query.get("path")
        if query.get("filter") is not None:
            payload["filter"] = query.get("filter")
        if query.get("recursive") is not None:
            payload["recursive"] = query.get("recursive")
        if query.get("max_results") is not None:
            payload["max_results"] = query.get("max_results")
        return payload

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, Any]] = None,
        json_body: Any = None,
        data: Any = None,
        allowed_statuses: Optional[set[int]] = None,
        operation: str = "request",
    ):
        allowed_statuses = allowed_statuses or {200}
        session = (self.client or {}).get("session")
        if session is None:
            raise ConfigError("Connector is not configured")

        def do_request():
            try:
                response = session.request(
                    method=method,
                    url=url,
                    params=params,
                    headers=headers,
                    json=json_body,
                    data=data,
                    timeout=float(self.config.get("read_timeout_seconds", self.timeout_seconds)),
                )
            except requests.exceptions.Timeout as exc:
                raise TransientConnectionError(f"Ignition {operation} request timed out", details={"url": url}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError(f"Ignition {operation} connection failed", details={"url": url}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError(f"Ignition TLS/SSL error during {operation}", details={"url": url}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError(f"Ignition HTTP client error during {operation}", details={"url": url, "error": str(exc)}) from exc

            if response.status_code in allowed_statuses:
                return response
            self._raise_for_status(response, operation=operation)
            return response

        response, retry_info = self.with_retry(do_request)
        log_event(
            "info",
            "ignition.http.request",
            connector=self.connector_id,
            operation=operation,
            method=method,
            url=url,
            status_code=response.status_code,
            retry=retry_info,
        )
        return response

    def _raise_for_status(self, response: requests.Response, *, operation: str) -> None:
        details = {
            "status_code": response.status_code,
            "url": response.url,
            "reason": response.reason,
            "response_preview": response.text[:1000] if getattr(response, "text", None) else "",
        }
        if response.status_code in {401, 403}:
            raise AuthError(f"Ignition authentication/authorization failed during {operation}", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError(f"Ignition endpoint not found during {operation}", details=details)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                details["retry_after"] = retry_after
            raise RateLimitError(f"Ignition rate limit during {operation}", details=details)
        if response.status_code in {408, 425, 502, 503, 504}:
            raise TransientConnectionError(f"Ignition transient HTTP error during {operation}", details=details)
        if 400 <= response.status_code < 500:
            raise PermanentConnectionError(f"Ignition client-side HTTP error during {operation}", details=details)
        raise TransientConnectionError(f"Ignition server-side HTTP error during {operation}", details=details)

    def _normalize_response(self, response: requests.Response) -> Any:
        content_type = response.headers.get("Content-Type", "").lower()
        if response.status_code == 204:
            return {"records": []}
        if "application/json" in content_type or "+json" in content_type:
            try:
                return response.json()
            except ValueError as exc:
                raise ReadError("Ignition returned invalid JSON", details={"url": response.url}) from exc
        text = response.text
        stripped = text.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.loads(stripped)
            except ValueError:
                pass
        return {
            "records": [{
                "type": "text",
                "content": text,
            }],
            "content_type": content_type or "text/plain",
        }

    def _records_from_payload(self, payload: Any, query: Dict[str, Any]) -> List[dict]:
        tabular = self._materialize_tabular_payload(payload)
        if tabular is not None:
            return [self._normalize_record(item, query) for item in tabular]
        if isinstance(payload, list):
            return [self._normalize_record(item, query) for item in payload]
        if isinstance(payload, dict):
            record_path = query.get("record_path")
            if record_path:
                extracted = self._extract_path(payload, str(record_path))
                tabular = self._materialize_tabular_payload(extracted)
                if tabular is not None:
                    return [self._normalize_record(item, query) for item in tabular]
                if isinstance(extracted, list):
                    return [self._normalize_record(item, query) for item in extracted]
                if extracted is not None:
                    return [self._normalize_record(extracted, query)]
            for candidate in self.DEFAULT_RECORD_PATHS:
                extracted = self._extract_path(payload, candidate)
                tabular = self._materialize_tabular_payload(extracted)
                if tabular is not None:
                    return [self._normalize_record(item, query) for item in tabular]
                if isinstance(extracted, list):
                    return [self._normalize_record(item, query) for item in extracted]
            return [self._normalize_record(payload, query)]
        return [{"value": payload}]

    def _normalize_record(self, item: Any, query: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(item, dict):
            return {"value": item}
        normalized = dict(item)
        operation = query.get("operation")
        if operation == "current":
            if "fullPath" in normalized and "path" not in normalized:
                normalized["path"] = str(normalized["fullPath"])
            if "tagPath" in normalized and "path" not in normalized:
                normalized["path"] = str(normalized["tagPath"])
            if "qualifiedValue" in normalized and isinstance(normalized["qualifiedValue"], dict):
                qv = normalized["qualifiedValue"]
                normalized.setdefault("value", qv.get("value"))
                normalized.setdefault("quality", qv.get("quality"))
                normalized.setdefault("timestamp", qv.get("timestamp"))
            if normalized.get("path") and "name" not in normalized:
                normalized["name"] = str(normalized["path"]).split("/")[-1]
        elif operation == "history":
            if "t_stamp" in normalized and "timestamp" not in normalized:
                normalized["timestamp"] = normalized.get("t_stamp")
            if "timestamp" not in normalized:
                for candidate in ["timestamp", "t_stamp", "ts", "time", "eventTime"]:
                    if candidate in normalized and normalized.get(candidate) is not None:
                        normalized["timestamp"] = normalized.get(candidate)
                        break
            if "path" not in normalized:
                for candidate in ["fullPath", "tagPath", "tag_path", "tag", "name"]:
                    if normalized.get(candidate) not in (None, ""):
                        normalized["path"] = normalized.get(candidate)
                        break
            if "path" not in normalized and len(query.get("paths", [])) == 1:
                normalized["path"] = query["paths"][0]
        elif operation == "request":
            if "fullPath" in normalized and "path" not in normalized:
                normalized["path"] = str(normalized["fullPath"])
        if normalized.get("path") and "display_path" not in normalized:
            normalized["display_path"] = normalized.get("path")
        if "tagType" in normalized and "node_type" not in normalized:
            normalized["node_type"] = normalized.get("tagType")
        if "dataType" in normalized and "value_type" not in normalized:
            normalized["value_type"] = normalized.get("dataType")
        if normalized.get("path") and "asset_hint" not in normalized:
            normalized["asset_hint"] = str(normalized["path"]).strip("[]").split("/")[0]
        return normalized

    def _materialize_tabular_payload(self, value: Any) -> Optional[List[Dict[str, Any]]]:
        if isinstance(value, dict):
            columns = value.get("columns")
            rows = value.get("rows")
            if isinstance(columns, list) and isinstance(rows, list):
                names = [self._column_name(item, index=i) for i, item in enumerate(columns)]
                materialized: List[Dict[str, Any]] = []
                for row in rows:
                    if isinstance(row, dict):
                        materialized.append(dict(row))
                    elif isinstance(row, list):
                        materialized.append({names[i]: row[i] if i < len(row) else None for i in range(len(names))})
                    else:
                        materialized.append({"value": row})
                return materialized
        return None

    def _column_name(self, item: Any, *, index: int) -> str:
        if isinstance(item, dict):
            for key in ["name", "field", "key", "id"]:
                if item.get(key) not in (None, ""):
                    return str(item.get(key))
        text = str(item).strip() if item not in (None, "") else ""
        return text or f"column_{index}"

    def _collect_metadata(self, payload: Dict[str, Any], *, exclude_paths: set[str]) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        for key, value in payload.items():
            if key in exclude_paths:
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                metadata[key] = value
            elif isinstance(value, dict) and key in self.SIMPLE_METADATA_KEYS:
                metadata[key] = value
        return metadata

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise ConfigError("Connector is not connected")

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, AuthError):
            return {"code": "auth_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, RateLimitError):
            return {"code": "rate_limit", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ConfigError):
            code = "not_connected" if str(exc) == "Connector is not connected" else "config_error"
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, DiscoverError):
            return {"code": "discover_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ReadError):
            return {"code": "read_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, PermanentConnectionError):
            return {"code": "permanent_connection_error", "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, TransientConnectionError):
            return {"code": "transient_connection_error", "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "connector_error", "message": str(exc), "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {}}

    def _public_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "method": request_spec.get("method"),
            "url": request_spec.get("url"),
            "params": request_spec.get("params") or {},
            "headers": self._sanitize_headers(request_spec.get("headers") or {}),
            "json": self._sanitize_for_log(request_spec.get("json")),
            "data": self._sanitize_for_log(request_spec.get("data")),
        }

    def _sanitize_for_log(self, value: Any) -> Any:
        sensitive = {"password", "access_token", "token", "session_cookie", "cookie", "authorization", "requests_auth"}
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                output[key] = "***" if str(key).lower() in sensitive and item else self._sanitize_for_log(item)
            return output
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self._sanitize_for_log(item) for item in value)
        return value

    def _sanitize_headers(self, headers: Dict[str, Any]) -> Dict[str, Any]:
        sensitive = {"authorization", "cookie", "set-cookie", "x-api-key", "api-key"}
        output = {}
        for key, value in headers.items():
            output[key] = "***" if str(key).lower() in sensitive and value else value
        return output

    def _build_base_url(self, config: Dict[str, Any]) -> str:
        base_url = self._optional_string(config.get("base_url"))
        if base_url:
            if not base_url.startswith(("http://", "https://")):
                raise ConfigError("base_url must start with http:// or https://")
            return base_url.rstrip("/")
        host = self._optional_string(config.get("host"))
        if not host:
            raise ConfigError("host or base_url is required")
        use_tls = self._coerce_bool(config.get("use_tls", config.get("tls", True)), field="use_tls")
        port_default = 8043 if use_tls else 8088
        port = self._coerce_int(config.get("port", port_default), field="port", minimum=1, maximum=65535)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}"

    def _resolve_endpoint_url(self, base_url: str, resource_path: str, api_prefix: str, endpoint_path: Optional[str]) -> Optional[str]:
        if endpoint_path in (None, ""):
            return None
        text = str(endpoint_path)
        if text.startswith(("http://", "https://")):
            return text
        combined = self._join_url_path(resource_path, api_prefix, text)
        return self._absolute_url(base_url, combined)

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

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "y", "on"}:
                return True
            if lowered in {"false", "0", "no", "n", "off", ""}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
        try:
            out = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and out > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return out

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return out

    def _coerce_mapping(self, value: Any, *, field: str) -> Dict[str, Any]:
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise ConfigError(f"{field} must be a dictionary")
        return dict(value)

    def _coerce_optional_mapping(self, value: Any, *, field: str) -> Optional[Dict[str, Any]]:
        if value in (None, ""):
            return None
        return self._coerce_mapping(value, field=field)

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

    def _extract_path(self, payload: Any, path: str) -> Any:
        current = payload
        token = ""
        tokens: List[str] = []
        i = 0
        while i < len(path):
            ch = path[i]
            if ch == ".":
                if token:
                    tokens.append(token)
                    token = ""
                i += 1
                continue
            if ch == "[":
                if token:
                    tokens.append(token)
                    token = ""
                end = path.find("]", i)
                if end == -1:
                    return None
                tokens.append(path[i + 1:end])
                i = end + 1
                continue
            token += ch
            i += 1
        if token:
            tokens.append(token)
        for token in tokens:
            if isinstance(current, list):
                try:
                    current = current[int(token)]
                except (ValueError, IndexError):
                    return None
            elif isinstance(current, dict):
                if token not in current:
                    return None
                current = current[token]
            else:
                return None
        return current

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


class NodeRedApiConnector(BaseConnector):
    connector_id = "node_red_api"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_PORT = 1880
    DEFAULT_API_VERSION = "v2"
    DEFAULT_CLIENT_ID = "node-red-admin"
    DEFAULT_SCOPE = "*"
    REDACTED_HEADER_NAMES = {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "apikey",
        "cookie",
        "set-cookie",
    }
    VALID_AUTH_MODES = {"auto", "none", "credentials", "bearer", "basic"}
    VALID_OPERATIONS = {
        "auth_login",
        "settings",
        "diagnostics",
        "flows",
        "flow",
        "flow_state",
        "nodes",
        "module",
        "module_set",
        "request",
    }
    SIMPLE_METADATA_KEYS = {"rev", "version", "httpNodeRoot", "runtimeState", "state"}

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            session = requests.Session()
            session.headers.update(normalized["headers"])
            session.verify = normalized["verify_tls"]
            if normalized.get("basic_auth"):
                session.auth = normalized["basic_auth"]
            if normalized.get("access_token"):
                session.headers["Authorization"] = f"Bearer {normalized['access_token']}"

            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.base_delay_seconds = normalized["retry_base_delay_seconds"]
            self.retry_policy.backoff_multiplier = normalized["retry_backoff_multiplier"]
            self.retry_policy.max_delay_seconds = normalized["retry_max_delay_seconds"]

            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "auth_login_url": normalized["auth_login_url"],
                "auth_token_url": normalized["auth_token_url"],
                "auth_revoke_url": normalized["auth_revoke_url"],
                "settings_url": normalized["settings_url"],
                "diagnostics_url": normalized["diagnostics_url"],
                "flows_url": normalized["flows_url"],
                "flow_state_url": normalized["flow_state_url"],
                "nodes_url": normalized["nodes_url"],
                "verify_tls": normalized["verify_tls"],
            }
            self.config = normalized
            source = self.source(
                host=normalized["base_url"],
                source_type="scada",
                vendor="node_red",
                extra={
                    "api_version": normalized["api_version"],
                    "auth_mode": normalized["auth_mode"],
                    "admin_root": normalized["admin_root"],
                },
            )
            log_event(
                "info",
                "node_red_api.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )
            self.connected = True

            if normalized.get("dry_run"):
                return True

            auth_scheme = None
            if normalized.get("preflight_auth_login", True):
                auth_response = self._request_once(
                    "GET",
                    normalized["auth_login_url"],
                    operation="auth_login",
                    allowed_statuses={200},
                )
                auth_scheme = self._normalize_response(auth_response)
                log_event(
                    "info",
                    "node_red_api.connect.auth_login",
                    connector=self.connector_id,
                    auth_scheme=self._sanitize_for_log(auth_scheme),
                )

            if normalized["auth_mode"] == "credentials":
                if isinstance(auth_scheme, dict) and auth_scheme == {}:
                    log_event(
                        "info",
                        "node_red_api.connect.auth_not_required",
                        connector=self.connector_id,
                        base_url=normalized["base_url"],
                    )
                else:
                    access_token = self._exchange_credentials_for_token(normalized, session)
                    session.headers["Authorization"] = f"Bearer {access_token}"
                    self.config["access_token"] = access_token

            if normalized.get("preflight_on_connect", True):
                settings_response = self._request_once(
                    "GET",
                    normalized["settings_url"],
                    operation="settings",
                    allowed_statuses={200},
                )
                settings_payload = self._normalize_response(settings_response)
                log_event(
                    "info",
                    "node_red_api.connect.preflight_ok",
                    connector=self.connector_id,
                    settings=self._sanitize_for_log(settings_payload if isinstance(settings_payload, dict) else {"type": type(settings_payload).__name__}),
                )

            return True
        except Exception as exc:
            log_event(
                "error",
                "node_red_api.connect.failed",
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
                    if self.connected and self.config.get("revoke_token_on_disconnect") and self.config.get("access_token"):
                        try:
                            session.post(
                                self.client["auth_revoke_url"],
                                data={"token": self.config["access_token"]},
                                timeout=float(self.config.get("read_timeout_seconds", self.timeout_seconds)),
                            )
                        except Exception:
                            pass
                    session.close()
                except Exception:
                    pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="node_red")
        try:
            effective = self._normalize_query(query)
            request_spec = self._build_request_spec(effective, allow_unconnected=effective.get("dry_run", False))
            if effective.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "operation": effective["operation"],
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    {
                        "mode": "dry_run",
                        "request": self._public_request_spec(request_spec),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            response = self._request_once(
                request_spec["method"],
                request_spec["url"],
                params=request_spec.get("params"),
                headers=request_spec.get("headers"),
                json_body=request_spec.get("json"),
                data=request_spec.get("data"),
                operation=effective["operation"],
                allowed_statuses={200, 204},
            )
            payload = self._normalize_response(response)
            records = self._records_from_payload(payload, effective)
            metadata = {
                "operation": effective["operation"],
                "status_code": response.status_code,
                "content_type": response.headers.get("Content-Type", ""),
                "request": self._public_request_spec(request_spec),
                "record_count": len(records),
                "api_version": self.config.get("api_version"),
            }
            if isinstance(payload, dict):
                metadata.update(self._collect_metadata(payload))
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "node_red_api.read.failed",
                connector=self.connector_id,
                source=source,
                error=self._sanitize_for_log(error_payload),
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
        source = self._last_source or self.source(source_type="scada", vendor="node_red")
        try:
            self._ensure_connected()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "settings_url": self.client["settings_url"],
                        "flows_url": self.client["flows_url"],
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            auth_response = self._request_once(
                "GET",
                self.client["auth_login_url"],
                operation="auth_login",
                allowed_statuses={200},
            )
            auth_payload = self._normalize_response(auth_response)

            settings_response = self._request_once(
                "GET",
                self.client["settings_url"],
                operation="settings",
                allowed_statuses={200},
            )
            settings_payload = self._normalize_response(settings_response)
            record: Dict[str, Any] = {
                "test": "connected",
                "auth_login_status_code": auth_response.status_code,
                "settings_status_code": settings_response.status_code,
                "base_url": self.client["base_url"],
                "admin_root": self.config.get("admin_root"),
                "api_version": self.config.get("api_version"),
            }
            if isinstance(settings_payload, dict):
                record["runtime_version"] = settings_payload.get("version")
                record["httpNodeRoot"] = settings_payload.get("httpNodeRoot")
                if settings_payload.get("user") is not None:
                    record["user"] = settings_payload.get("user")
            if isinstance(auth_payload, dict):
                record["auth_scheme"] = auth_payload.get("type", "none") if auth_payload else "none"
            metadata = {
                "api_version": self.config.get("api_version"),
                "preflight_summary": {
                    "auth_required": bool(auth_payload) if isinstance(auth_payload, dict) else None,
                    "settings_version": settings_payload.get("version") if isinstance(settings_payload, dict) else None,
                    "settings_user_present": bool(settings_payload.get("user")) if isinstance(settings_payload, dict) else False,
                },
            }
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
        source = self._last_source or self.source(source_type="scada", vendor="node_red")
        items: List[dict] = [{
            "type": "configuration",
            "source": source,
            "base_url": self.config.get("base_url") if self.config else None,
            "admin_root": self.config.get("admin_root") if self.config else None,
            "api_version": self.config.get("api_version") if self.config else self.DEFAULT_API_VERSION,
            "supported_operations": sorted(self.VALID_OPERATIONS),
            "notes": [
                "This connector targets the Node-RED Admin HTTP API.",
                "It covers runtime/admin resources such as settings, diagnostics, flows, flow state and installed nodes.",
                "It does not call arbitrary HTTP In/HTTP Response endpoints published by user flows; use node_red_flow_api for that integration surface.",
            ],
        }]
        if not self.connected or not self.client:
            return items
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run",
                "source": source,
                "hint": "Disable dry_run to inspect the live Node-RED runtime via /auth/login, /settings, /nodes and /flows.",
            })
            return items
        try:
            auth_payload = self._normalize_response(
                self._request_once("GET", self.client["auth_login_url"], operation="auth_login", allowed_statuses={200})
            )
            settings_payload = self._normalize_response(
                self._request_once("GET", self.client["settings_url"], operation="settings", allowed_statuses={200})
            )
            nodes_payload = self._normalize_response(
                self._request_once("GET", self.client["nodes_url"], operation="nodes", allowed_statuses={200})
            )
            flows_payload = self._normalize_response(
                self._request_once(
                    "GET",
                    self.client["flows_url"],
                    headers={"Node-RED-API-Version": self.config.get("api_version", self.DEFAULT_API_VERSION)},
                    operation="flows",
                    allowed_statuses={200},
                )
            )
            items.append({
                "type": "auth",
                "source": source,
                "scheme": auth_payload,
            })
            items.append({
                "type": "settings",
                "source": source,
                "version": settings_payload.get("version") if isinstance(settings_payload, dict) else None,
                "httpNodeRoot": settings_payload.get("httpNodeRoot") if isinstance(settings_payload, dict) else None,
                "user": settings_payload.get("user") if isinstance(settings_payload, dict) else None,
                "runtime_summary": self._settings_runtime_summary(settings_payload if isinstance(settings_payload, dict) else {}),
            })
            node_sets = self._records_from_payload(nodes_payload, {"operation": "nodes"})
            items.append({
                "type": "nodes",
                "source": source,
                "count": len(node_sets),
                "module_count": len({record.get("module") or record.get("name") or record.get("module_id") for record in node_sets}),
                "preview": node_sets[: int(self.config.get("discover_preview_limit", 25))],
            })
            flow_records = self._records_from_payload(flows_payload, {"operation": "flows"})
            tab_count = len([record for record in flow_records if record.get("type") == "tab"])
            subflow_count = len([record for record in flow_records if record.get("type") == "subflow"])
            items.append({
                "type": "flows",
                "source": source,
                "flow_count": len(flow_records),
                "tab_count": tab_count,
                "subflow_count": subflow_count,
                "preview": flow_records[: int(self.config.get("discover_preview_limit", 25))],
                "rev": flows_payload.get("rev") if isinstance(flows_payload, dict) else None,
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["base_url"] = self._build_base_url(normalized)
        normalized["admin_root"] = self._normalize_root_path(normalized.get("admin_root", "/"))
        normalized["api_version"] = str(normalized.get("api_version", self.DEFAULT_API_VERSION)).lower()
        if normalized["api_version"] not in {"v1", "v2"}:
            raise ConfigError("api_version must be v1 or v2")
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
        normalized["preflight_auth_login"] = self._coerce_bool(normalized.get("preflight_auth_login", True), field="preflight_auth_login")
        normalized["revoke_token_on_disconnect"] = self._coerce_bool(normalized.get("revoke_token_on_disconnect", False), field="revoke_token_on_disconnect")
        normalized["discover_preview_limit"] = self._coerce_int(normalized.get("discover_preview_limit", 25), field="discover_preview_limit", minimum=1)

        auth_mode = str(normalized.get("auth_mode", "auto")).lower()
        if auth_mode not in self.VALID_AUTH_MODES:
            raise ConfigError("auth_mode must be one of auto, none, credentials, bearer, basic")
        normalized["auth_mode"] = self._resolve_auth_mode(auth_mode, normalized)

        headers = self._coerce_mapping(normalized.get("headers"), field="headers")
        if normalized.get("user_agent"):
            headers.setdefault("User-Agent", str(normalized["user_agent"]))
        headers.setdefault("Accept", "application/json, text/plain;q=0.9, */*;q=0.8")
        headers.setdefault("Node-RED-API-Version", normalized["api_version"])
        normalized["headers"] = headers

        normalized["client_id"] = str(normalized.get("client_id", self.DEFAULT_CLIENT_ID))
        normalized["scope"] = str(normalized.get("scope", self.DEFAULT_SCOPE))
        normalized["basic_auth"] = None
        normalized["access_token"] = self._optional_string(normalized.get("access_token") or normalized.get("token"))
        if normalized["auth_mode"] == "credentials":
            self.require(normalized, ["username", "password"])
        elif normalized["auth_mode"] == "bearer":
            if not normalized["access_token"]:
                raise ConfigError("access_token or token is required when auth_mode=bearer")
        elif normalized["auth_mode"] == "basic":
            self.require(normalized, ["username", "password"])
            normalized["basic_auth"] = (str(normalized["username"]), str(normalized["password"]))

        normalized["auth_login_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/auth/login")
        normalized["auth_token_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/auth/token")
        normalized["auth_revoke_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/auth/revoke")
        normalized["settings_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/settings")
        normalized["diagnostics_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/diagnostics")
        normalized["flows_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/flows")
        normalized["flow_state_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/flows/state")
        normalized["nodes_url"] = self._admin_url(normalized["base_url"], normalized["admin_root"], "/nodes")
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        operation = str(effective.get("operation") or effective.get("mode") or "settings").lower()
        if operation not in self.VALID_OPERATIONS:
            raise ConfigError(f"operation must be one of {', '.join(sorted(self.VALID_OPERATIONS))}")
        effective["operation"] = operation
        if operation == "flow" and not effective.get("flow_id"):
            flow_id = effective.get("id")
            if flow_id:
                effective["flow_id"] = flow_id
        if operation == "flow" and not effective.get("flow_id"):
            raise ConfigError("flow_id is required for operation=flow")
        if operation == "module" and not effective.get("module"):
            raise ConfigError("module is required for operation=module")
        if operation == "module_set" and (not effective.get("module") or not effective.get("set")):
            raise ConfigError("module and set are required for operation=module_set")
        if effective.get("params") is not None and not isinstance(effective.get("params"), dict):
            raise ConfigError("params must be a dictionary")
        if effective.get("headers") is not None and not isinstance(effective.get("headers"), dict):
            raise ConfigError("headers must be a dictionary")
        if effective.get("json") is not None and effective.get("data") is not None:
            raise ConfigError("json and data cannot both be provided")
        return effective

    def _build_request_spec(self, query: Dict[str, Any], allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        operation = query["operation"]
        base_headers = dict((self.client or {}).get("session").headers) if self.client and self.client.get("session") else dict(self.config.get("headers", {}))
        headers = dict(base_headers)
        headers.update(self._coerce_optional_mapping(query.get("headers"), field="headers") or {})
        params = self._coerce_optional_mapping(query.get("params"), field="params") or None

        if operation == "request":
            path = query.get("path")
            if not path:
                raise ConfigError("path is required for operation=request")
            url = str(path) if str(path).startswith(("http://", "https://")) else self._admin_url(self.config["base_url"], self.config["admin_root"], str(path))
            return {
                "method": str(query.get("method", "GET")).upper(),
                "url": url,
                "params": params,
                "headers": headers,
                "json": query.get("json"),
                "data": query.get("data"),
            }
        if operation == "auth_login":
            return {"method": "GET", "url": self.config["auth_login_url"], "params": None, "headers": headers, "json": None, "data": None}
        if operation == "settings":
            return {"method": "GET", "url": self.client["settings_url"] if self.client else self.config["settings_url"], "params": params, "headers": headers, "json": None, "data": None}
        if operation == "diagnostics":
            return {"method": "GET", "url": self.client["diagnostics_url"] if self.client else self.config["diagnostics_url"], "params": params, "headers": headers, "json": None, "data": None}
        if operation == "flows":
            return {"method": "GET", "url": self.client["flows_url"] if self.client else self.config["flows_url"], "params": params, "headers": headers, "json": None, "data": None}
        if operation == "flow_state":
            return {"method": "GET", "url": self.client["flow_state_url"] if self.client else self.config["flow_state_url"], "params": params, "headers": headers, "json": None, "data": None}
        if operation == "flow":
            return {
                "method": "GET",
                "url": self._admin_url(self.config["base_url"], self.config["admin_root"], f"/flow/{query['flow_id']}"),
                "params": params,
                "headers": headers,
                "json": None,
                "data": None,
            }
        if operation == "nodes":
            return {"method": "GET", "url": self.client["nodes_url"] if self.client else self.config["nodes_url"], "params": params, "headers": headers, "json": None, "data": None}
        if operation == "module":
            return {
                "method": "GET",
                "url": self._admin_url(self.config["base_url"], self.config["admin_root"], f"/nodes/{query['module']}"),
                "params": params,
                "headers": headers,
                "json": None,
                "data": None,
            }
        return {
            "method": "GET",
            "url": self._admin_url(self.config["base_url"], self.config["admin_root"], f"/nodes/{query['module']}/{query['set']}"),
            "params": params,
            "headers": headers,
            "json": None,
            "data": None,
        }

    def _exchange_credentials_for_token(self, config: Dict[str, Any], session: requests.Session) -> str:
        payload = {
            "client_id": config["client_id"],
            "grant_type": "password",
            "scope": config["scope"],
            "username": str(config["username"]),
            "password": str(config["password"]),
        }

        def do_request():
            try:
                response = session.post(
                    config["auth_token_url"],
                    data=payload,
                    timeout=float(config.get("connect_timeout_seconds", self.timeout_seconds)),
                )
            except requests.exceptions.Timeout as exc:
                raise TransientConnectionError("Node-RED auth token request timed out", details={"url": config["auth_token_url"]}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError("Node-RED auth token connection failed", details={"url": config["auth_token_url"]}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError("Node-RED TLS/SSL error during token exchange", details={"url": config["auth_token_url"]}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError("Node-RED HTTP client error during token exchange", details={"url": config["auth_token_url"], "error": str(exc)}) from exc
            if response.status_code != 200:
                self._raise_for_status(response, operation="auth_token")
            return response

        response, retry_info = self.with_retry(do_request)
        log_event(
            "info",
            "node_red_api.auth.token_exchanged",
            connector=self.connector_id,
            url=config["auth_token_url"],
            status_code=response.status_code,
            retry=retry_info,
        )
        try:
            token_payload = response.json()
        except ValueError as exc:
            raise AuthError("Node-RED auth token response was not valid JSON", details={"url": config["auth_token_url"]}) from exc
        access_token = token_payload.get("access_token")
        if not access_token:
            raise AuthError("Node-RED auth token response did not include access_token", details=self._sanitize_for_log(token_payload))
        return str(access_token)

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
                raise TransientConnectionError(f"Node-RED {operation} request timed out", details={"url": url}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError(f"Node-RED {operation} connection failed", details={"url": url}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError(f"Node-RED TLS/SSL error during {operation}", details={"url": url}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError(f"Node-RED HTTP client error during {operation}", details={"url": url, "error": str(exc)}) from exc

            if response.status_code in allowed_statuses:
                return response
            self._raise_for_status(response, operation=operation)
            return response

        response, retry_info = self.with_retry(do_request)
        log_event(
            "info",
            "node_red_api.http.request",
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
            "response_preview": self._response_preview(response),
        }
        if response.status_code in {400}:
            raise PermanentConnectionError(f"Node-RED invalid request during {operation}", details=details)
        if response.status_code in {401, 403}:
            raise AuthError(f"Node-RED authentication/authorization failed during {operation}", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError(f"Node-RED endpoint not found during {operation}", details=details)
        if response.status_code == 409:
            raise PermanentConnectionError(f"Node-RED conflict during {operation}", details=details)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                details["retry_after"] = retry_after
            raise RateLimitError(f"Node-RED rate limit during {operation}", details=details)
        if response.status_code in {408, 425, 502, 503, 504}:
            raise TransientConnectionError(f"Node-RED transient HTTP error during {operation}", details=details)
        if 400 <= response.status_code < 500:
            raise PermanentConnectionError(f"Node-RED client-side HTTP error during {operation}", details=details)
        raise TransientConnectionError(f"Node-RED server-side HTTP error during {operation}", details=details)

    def _normalize_response(self, response: requests.Response) -> Any:
        if response.status_code == 204:
            return {"records": []}
        content_type = response.headers.get("Content-Type", "").lower()
        if "application/json" in content_type or "+json" in content_type:
            try:
                return response.json()
            except ValueError as exc:
                raise ReadError("Node-RED returned invalid JSON", details={"url": response.url}) from exc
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
        if isinstance(payload, list):
            return [self._normalize_record(item, query) for item in payload]
        if isinstance(payload, dict):
            operation = query.get("operation")
            if operation == "flows":
                flow_items = payload.get("flows") if isinstance(payload.get("flows"), list) else payload
                return self._records_from_payload(flow_items, {"operation": "flows"})
            if operation == "flow_state" and isinstance(payload.get("state"), str):
                return [{"state": payload.get("state")}]
            if operation == "nodes" and isinstance(payload, list):
                return [self._normalize_record(item, query) for item in payload]
            if payload.get("records") and isinstance(payload.get("records"), list):
                return [self._normalize_record(item, query) for item in payload["records"]]
            return [self._normalize_record(payload, query)]
        return [{"value": payload}]

    def _normalize_record(self, item: Any, query: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(item, dict):
            return {"value": item}
        normalized = dict(item)
        operation = query.get("operation")
        if operation == "flow" and "id" in normalized:
            normalized.setdefault("flow_id", normalized.get("id"))
        if operation in {"flows", "flow"}:
            if "id" in normalized:
                normalized.setdefault("flow_id", normalized.get("id"))
            if "label" in normalized and "name" not in normalized:
                normalized["name"] = normalized.get("label")
            if normalized.get("z") is not None and "tab_id" not in normalized:
                normalized["tab_id"] = normalized.get("z")
            if normalized.get("type") == "tab":
                normalized.setdefault("flow_kind", "tab")
            elif str(normalized.get("type", "")).startswith("subflow"):
                normalized.setdefault("flow_kind", "subflow")
            elif normalized.get("z") is not None:
                normalized.setdefault("flow_kind", "node")
            if "type" in normalized and "node_type" not in normalized:
                normalized["node_type"] = normalized.get("type")
            normalized.setdefault("is_config_node", normalized.get("z") in (None, "", []))
        if operation in {"nodes", "module", "module_set"} or (
            "id" in normalized and ("module" in normalized or "/" in str(normalized.get("id")))
        ):
            if "id" in normalized and "module_id" not in normalized:
                normalized["module_id"] = normalized.get("id")
            if "module" not in normalized and normalized.get("module_id"):
                normalized["module"] = str(normalized.get("module_id")).split("/")[0]
            if normalized.get("enabled") is not None and "module_enabled" not in normalized:
                normalized["module_enabled"] = bool(normalized.get("enabled"))
        return normalized

    def _collect_metadata(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        for key, value in payload.items():
            if key in {"flows", "records"}:
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                metadata[key] = value
            elif isinstance(value, dict) and key in {"user"}:
                metadata[key] = value
            elif isinstance(value, dict) and key in self.SIMPLE_METADATA_KEYS:
                metadata[key] = value
        return metadata


    def _settings_runtime_summary(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        summary: Dict[str, Any] = {}
        for key in ["version", "httpNodeRoot", "httpAdminRoot", "paletteCategories", "disableEditor", "diagnostics"]:
            if key in payload:
                summary[key] = payload.get(key)
        if isinstance(payload.get("user"), dict):
            summary["user"] = {
                "username": payload["user"].get("username"),
                "permissions": payload["user"].get("permissions"),
            }
        return summary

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

    def _build_base_url(self, config: Dict[str, Any]) -> str:
        base_url = self._optional_string(config.get("base_url"))
        if base_url:
            if not base_url.startswith(("http://", "https://")):
                raise ConfigError("base_url must start with http:// or https://")
            return base_url.rstrip("/")
        host = self._optional_string(config.get("host"))
        if not host:
            raise ConfigError("host or base_url is required")
        use_tls = self._coerce_bool(config.get("use_tls", config.get("tls", False)), field="use_tls")
        port = self._coerce_int(config.get("port", self.DEFAULT_PORT), field="port", minimum=1, maximum=65535)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}"

    def _resolve_auth_mode(self, auth_mode: str, config: Dict[str, Any]) -> str:
        if auth_mode != "auto":
            return auth_mode
        if config.get("access_token") or config.get("token"):
            return "bearer"
        if config.get("username"):
            return "credentials"
        return "none"

    def _normalize_root_path(self, path: Any) -> str:
        text = self._optional_string(path) or "/"
        if not text.startswith("/"):
            text = "/" + text
        return text.rstrip("/") or "/"

    def _admin_url(self, base_url: str, admin_root: str, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        combined = self._join_url_path(admin_root, path)
        return urljoin(base_url.rstrip("/") + "/", combined.lstrip("/"))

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

    def _response_preview(self, response: requests.Response) -> str:
        content_type = response.headers.get("Content-Type", "")
        text = getattr(response, "text", "") or ""
        if "json" in content_type.lower() or text.strip().startswith(("{", "[")) or content_type.lower().startswith("text/"):
            return text[:1000]
        return (response.content or b"")[:64].hex()

    def _public_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "method": request_spec.get("method"),
            "url": request_spec.get("url"),
            "params": request_spec.get("params") or {},
            "headers": self._sanitize_headers(request_spec.get("headers") or {}),
            "json": self._sanitize_for_log(request_spec.get("json")),
            "data": self._sanitize_for_log(request_spec.get("data")),
        }

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                key_text = str(key)
                if key_text.lower() == "headers":
                    output[key_text] = self._sanitize_headers(item)
                else:
                    output[key_text] = self._sanitize_for_log(item, key_name=key_text)
            return output
        if isinstance(value, list):
            return [self._sanitize_for_log(item, key_name=key_name) for item in value]
        if isinstance(value, tuple):
            return tuple(self._sanitize_for_log(item, key_name=key_name) for item in value)
        if any(marker in lowered for marker in ("password", "token", "secret", "auth", "cookie")):
            return "***" if value not in (None, "") else value
        return value

    def _sanitize_headers(self, headers: Dict[str, Any]) -> Dict[str, Any]:
        output = {}
        for key, value in headers.items():
            lowered = str(key).lower()
            output[key] = "***" if lowered in self.REDACTED_HEADER_NAMES or any(marker in lowered for marker in ("token", "secret", "key", "auth", "cookie")) else value
        return output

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
        if isinstance(value, dict):
            return dict(value)
        raise ConfigError(f"{field} must be a dictionary")

    def _coerce_optional_mapping(self, value: Any, *, field: str) -> Optional[Dict[str, Any]]:
        if value in (None, ""):
            return None
        return self._coerce_mapping(value, field=field)

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

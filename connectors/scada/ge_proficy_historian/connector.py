from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin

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

logger = logging.getLogger(__name__)


class GeProficyHistorianConnector(BaseConnector):
    """GE Digital Proficy Historian connector over a northbound REST/Web API layer.

    Scope intentionally covered:
    - Proficy Historian deployments that expose HTTP/JSON access through a Historian
      REST API, Web API facade, gateway, reverse proxy or integration middleware.
    - Connectivity testing, tag discovery previews, current value reads and historical reads.
    - Flexible endpoint templates because real Proficy Historian REST deployments vary by
      version, add-on, gateway and customer-specific publication path.

    Explicitly out of scope:
    - Native Windows-only SDK coupling.
    - Direct OLE DB/COM/Excel add-in automation.
    - Proficy MES workflows, CIMPLICITY screens, collectors/archivers administration.
    - Write/backfill operations.
    """

    connector_id = "ge_proficy_historian"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_API_PATH = "/historian-rest-api/v1"
    VALID_AUTH_MODES = {"basic", "bearer", "none", "api_key"}
    VALID_OPERATIONS = {"current", "history", "request"}

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        self.disconnect()
        try:
            normalized = self._normalize_config(config)
            session = requests.Session()
            session.headers.update(normalized["headers"])
            session.verify = normalized["verify_tls"]
            session.auth = normalized["requests_auth"]
            if normalized.get("bearer_token"):
                session.headers["Authorization"] = f"Bearer {normalized['bearer_token']}"
            if normalized.get("api_key_header") and normalized.get("api_key"):
                session.headers[normalized["api_key_header"]] = normalized["api_key"]

            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "api_root": normalized["api_root"],
                "health_url": normalized["health_url"],
                "tags_url": normalized["tags_url"],
            }
            self.config = normalized
            self.connected = True
            source = self.source(
                host=normalized["base_url"],
                source_type="scada",
                vendor="ge_digital",
                extra={
                    "product": "proficy_historian",
                    "transport": "rest",
                    "api_path": normalized["api_path"],
                    "auth_mode": normalized["auth_mode"],
                },
            )
            log_event(
                "info",
                "ge_proficy_historian.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )

            if normalized.get("dry_run"):
                return True
            if normalized.get("preflight_on_connect", True):
                self._request_once(
                    "GET",
                    normalized["health_url"],
                    allowed_statuses={200},
                    operation="connect_preflight",
                    timeout_override=normalized["connect_timeout_seconds"],
                )
            return True
        except Exception as exc:
            logger.warning("GE Proficy Historian connect failed: %s", exc)
            log_event(
                "error",
                "ge_proficy_historian.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        session = (self.client or {}).get("session") if isinstance(self.client, dict) else None
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="ge_digital", extra={"product": "proficy_historian"})
        try:
            effective = self._normalize_query(query)
            if effective.get("dry_run"):
                request_preview = self._dry_run_request_preview(effective)
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    [{"operation": effective["operation"], "url": request_preview.get("url"), "method": request_preview.get("method"), "result": "ok"}],
                    {"mode": "dry_run", "operation": effective["operation"], "request": request_preview},
                    time.time() - start,
                )

            self._ensure_connected()

            if effective["operation"] == "request":
                request_spec = self._build_request_spec(effective)
                response = self._request_once(
                    request_spec["method"],
                    request_spec["url"],
                    params=request_spec.get("params"),
                    headers=request_spec.get("headers"),
                    json_body=request_spec.get("json"),
                    data=request_spec.get("data"),
                    operation="request",
                )
                payload = self._normalize_response(response)
                records = self._records_from_payload(payload)
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    {
                        "operation": "request",
                        "status_code": response.status_code,
                        "request": self._public_request_spec(request_spec),
                        "record_count": len(records),
                    },
                    time.time() - start,
                )

            tags = self._resolve_tags(effective)
            if not tags:
                raise ConfigError("At least one historian tag is required")

            records: List[dict] = []
            issues: List[dict] = []
            for tag in tags:
                try:
                    if effective["operation"] == "current":
                        records.append(self._read_current_tag(tag, effective))
                    else:
                        records.extend(self._read_history_tag(tag, effective))
                except Exception as exc:
                    issues.append({"stage": "read", "target": tag.get("tag_name"), "error": self._error_payload(exc)})

            metadata = {
                "operation": effective["operation"],
                "requested_tags": len(tags),
                "resolved_tags": [item.get("tag_name") for item in tags],
                "record_count": len(records),
                "failed_tags": len(issues),
                "transport": "rest",
                "current_value_template": self.config.get("current_value_path_template"),
                "history_template": self.config.get("history_path_template"),
                "request_params": self._sanitize_for_log(dict(effective.get("params") or {})),
                "start_time": effective.get("start_time"),
                "end_time": effective.get("end_time"),
                "relative_range": {
                    "hours": effective.get("range_hours"),
                    "minutes": effective.get("range_minutes"),
                    "seconds": effective.get("range_seconds"),
                },
            }
            elapsed = time.time() - start
            if issues and records:
                return self.partial(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    metadata,
                    elapsed,
                    error={"code": "partial_read", "message": "Some historian tags could not be read", "details": {"issues": issues}},
                )
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "ge_proficy_historian.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="ge_digital", extra={"product": "proficy_historian"})
        try:
            self._ensure_connected()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "health_url": self.client["health_url"],
                        "tags_url": self.client["tags_url"],
                    }],
                    {"mode": "dry_run", "auth_mode": self.config.get("auth_mode")},
                    time.time() - start,
                )

            health_response = self._request_once("GET", self.client["health_url"], allowed_statuses={200}, operation="health_test")
            health_payload = self._normalize_response(health_response)

            tags_response = self._request_once(
                "GET",
                self.client["tags_url"],
                params=self._discover_params(query=self.config.get("discover_query"), limit=min(int(self.config.get("discover_limit", 25)), 10)),
                allowed_statuses={200},
                operation="tags_test",
            )
            tags_payload = self._normalize_response(tags_response)
            tags = self._extract_items(tags_payload)
            normalized_tags = [self._normalize_discovered_tag(item) for item in tags]

            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "health_url": self.client["health_url"],
                    "tags_url": self.client["tags_url"],
                    "tag_preview_count": len(normalized_tags),
                }],
                {
                    "auth_mode": self.config.get("auth_mode"),
                    "health": self._scalar_fields(health_payload),
                    "tags_preview": normalized_tags[:5],
                    "health_status_code": health_response.status_code,
                    "tags_status_code": tags_response.status_code,
                    "discover_query": self.config.get("discover_query"),
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="scada", vendor="ge_digital", extra={"product": "proficy_historian"})
        items: List[dict] = [
            {
                "type": "notes",
                "source": source,
                "integration": "proficy_historian_rest",
                "relation": [
                    "This connector targets Proficy Historian through a northbound REST/Web API layer or equivalent HTTP/JSON gateway.",
                    "Real customer deployments vary by version and gateway, so endpoint paths and query parameter names are configurable rather than hard-coded to one undocumented build.",
                    "Current values, historical values and lightweight tag discovery are covered; MES/CIMPLICITY-specific functionality is intentionally excluded.",
                ],
            }
        ]
        if self.config:
            items.append(
                {
                    "type": "configuration",
                    "source": source,
                    "base_url": self.config.get("base_url"),
                    "api_root": self.config.get("api_root"),
                    "health_url": self.config.get("health_url"),
                    "tags_url": self.config.get("tags_url"),
                    "current_value_path_template": self.config.get("current_value_path_template"),
                    "history_path_template": self.config.get("history_path_template"),
                    "auth_mode": self.config.get("auth_mode"),
                    "verify_tls": self.config.get("verify_tls"),
                }
            )
        if not self.connected or not self.client:
            return items
        if self.config.get("dry_run"):
            items.append(
                {
                    "type": "dry_run",
                    "source": source,
                    "available_operations": ["current", "history", "request"],
                    "examples": [
                        {"tag_name": "Plant1.Line2.Tank101.Level"},
                        {"tag_name": "Utilities.Boiler01.SteamFlow", "start_time": "2026-04-20T00:00:00Z", "end_time": "2026-04-20T01:00:00Z"},
                    ],
                }
            )
            return items
        try:
            tags_response = self._request_once(
                "GET",
                self.client["tags_url"],
                params=self._discover_params(query=self.config.get("discover_query"), limit=int(self.config.get("discover_limit", 25))),
                allowed_statuses={200},
                operation="discover_tags",
            )
            tags_payload = self._normalize_response(tags_response)
            tags = [self._normalize_discovered_tag(item) for item in self._extract_items(tags_payload)]
            items.append(
                {
                    "type": "tags",
                    "source": source,
                    "items": tags[: int(self.config.get("discover_preview_limit", 25))],
                    "metadata": {
                        "count": len(tags),
                        "tags_url": self.client["tags_url"],
                        "query": self.config.get("discover_query"),
                    },
                }
            )
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["base_url"] = self._build_base_url(normalized)
        normalized["api_path"] = self._normalize_api_path(normalized.get("api_path", self.DEFAULT_API_PATH))
        normalized["api_root"] = self._absolute_url(normalized["base_url"], normalized["api_path"])
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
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
            raise ConfigError("auth_mode must be one of basic, bearer, none, api_key")

        headers = self._coerce_mapping(normalized.get("headers"), field="headers")
        headers.setdefault("Accept", "application/json, text/plain;q=0.9, */*;q=0.8")
        if normalized.get("user_agent"):
            headers.setdefault("User-Agent", str(normalized["user_agent"]))
        normalized["headers"] = headers
        normalized["requests_auth"] = None
        normalized["bearer_token"] = None
        normalized["api_key"] = None
        normalized["api_key_header"] = str(normalized.get("api_key_header") or "X-API-Key")

        if normalized["auth_mode"] == "basic":
            self.require(normalized, ["username", "password"])
            normalized["requests_auth"] = (str(normalized["username"]), str(normalized["password"]))
        elif normalized["auth_mode"] == "bearer":
            token = normalized.get("access_token") or normalized.get("token")
            if not token:
                raise ConfigError("access_token or token is required when auth_mode=bearer")
            normalized["bearer_token"] = str(token)
        elif normalized["auth_mode"] == "api_key":
            api_key = normalized.get("api_key") or normalized.get("token")
            if not api_key:
                raise ConfigError("api_key or token is required when auth_mode=api_key")
            normalized["api_key"] = str(api_key)

        normalized["health_path"] = self._normalize_relative_path(normalized.get("health_path", "/info"))
        normalized["tags_path"] = self._normalize_relative_path(normalized.get("tags_path", "/tags"))
        normalized["current_value_path_template"] = self._normalize_relative_path(normalized.get("current_value_path_template", "/tags/{tag_name}/current"))
        normalized["history_path_template"] = self._normalize_relative_path(normalized.get("history_path_template", "/tags/{tag_name}/history"))
        normalized["health_url"] = self._absolute_url(normalized["api_root"], normalized["health_path"])
        normalized["tags_url"] = self._absolute_url(normalized["api_root"], normalized["tags_path"])
        normalized["history_style"] = str(normalized.get("history_style", "query")).lower()
        if normalized["history_style"] not in {"query", "recorded", "sampled"}:
            raise ConfigError("history_style must be one of query, recorded, sampled")
        normalized["tag_name_field"] = str(normalized.get("tag_name_field", "tagName"))
        normalized["discover_query_param"] = str(normalized.get("discover_query_param", "q"))
        normalized["discover_limit_param"] = str(normalized.get("discover_limit_param", "limit"))
        normalized["history_start_param"] = str(normalized.get("history_start_param", "startTime"))
        normalized["history_end_param"] = str(normalized.get("history_end_param", "endTime"))
        normalized["history_max_count_param"] = str(normalized.get("history_max_count_param", "maxCount"))
        normalized["discover_limit"] = self._coerce_int(normalized.get("discover_limit", 25), field="discover_limit", minimum=1, maximum=1000)
        normalized["discover_preview_limit"] = self._coerce_int(normalized.get("discover_preview_limit", 25), field="discover_preview_limit", minimum=1, maximum=1000)
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        operation = str(effective.get("operation") or effective.get("mode") or "current").lower()
        if operation not in self.VALID_OPERATIONS:
            raise ConfigError("operation must be one of current, history, request")
        effective["operation"] = operation
        if operation in {"current", "history"}:
            targets = effective.get("targets")
            if targets is None:
                targets = effective.get("tags") or effective.get("tag") or effective.get("tag_names") or effective.get("tag_name")
            if isinstance(targets, str):
                targets = [targets]
            if isinstance(targets, dict):
                targets = [targets]
            if targets is None:
                raise ConfigError("tags/tag/tag_names/tag_name is required for current/history reads")
            if not isinstance(targets, list):
                raise ConfigError("tags/tag_names must be a list or string")
            normalized_targets = []
            for item in targets:
                if isinstance(item, dict):
                    name = item.get("tag_name") or item.get("tag") or item.get("name")
                    if name:
                        normalized_targets.append({"tag_name": str(name)})
                    continue
                text = str(item).strip()
                if text:
                    normalized_targets.append({"tag_name": text})
            if not normalized_targets:
                raise ConfigError("At least one non-empty historian tag is required")
            effective["targets"] = normalized_targets
        if operation == "history" and not any(effective.get(key) not in (None, "") for key in ["start_time", "end_time", "range_hours", "range_minutes", "range_seconds"]):
            raise ConfigError("history reads require start_time/end_time or a relative range")
        if effective.get("params") is not None and not isinstance(effective.get("params"), dict):
            raise ConfigError("params must be a dictionary")
        if effective.get("headers") is not None and not isinstance(effective.get("headers"), dict):
            raise ConfigError("headers must be a dictionary")
        if effective.get("json") is not None and effective.get("data") is not None:
            raise ConfigError("json and data cannot both be provided")
        return effective

    def _resolve_tags(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        seen = set()
        tags: List[Dict[str, Any]] = []
        for item in query.get("targets", []):
            tag_name = str(item.get("tag_name") or "").strip()
            if tag_name and tag_name not in seen:
                tags.append({"tag_name": tag_name})
                seen.add(tag_name)
        return tags

    def _read_current_tag(self, tag: Dict[str, Any], query: Dict[str, Any]) -> Dict[str, Any]:
        url = self._tag_template_url(self.config["current_value_path_template"], tag["tag_name"])
        params = dict(query.get("params") or {})
        response = self._request_once("GET", url, params=params or None, allowed_statuses={200}, operation="read_current")
        payload = self._normalize_response(response)
        return self._normalize_current_record(payload, tag)

    def _read_history_tag(self, tag: Dict[str, Any], query: Dict[str, Any]) -> List[Dict[str, Any]]:
        url = self._tag_template_url(self.config["history_path_template"], tag["tag_name"])
        params = self._history_params(query, tag["tag_name"])
        response = self._request_once("GET", url, params=params, allowed_statuses={200}, operation="read_history")
        payload = self._normalize_response(response)
        return self._normalize_history_records(payload, tag)

    def _history_params(self, query: Dict[str, Any], tag_name: str) -> Dict[str, Any]:
        params: Dict[str, Any] = dict(query.get("params") or {})
        params.setdefault(self.config["tag_name_field"], tag_name)
        if query.get("start_time") not in (None, ""):
            params[self.config["history_start_param"]] = query["start_time"]
        if query.get("end_time") not in (None, ""):
            params[self.config["history_end_param"]] = query["end_time"]
        if query.get("max_count") not in (None, ""):
            params[self.config["history_max_count_param"]] = int(query["max_count"])
        if query.get("range_hours") not in (None, "") and self.config["history_start_param"] not in params:
            params[self.config["history_start_param"]] = f"*-{float(query['range_hours'])}h"
        elif query.get("range_minutes") not in (None, "") and self.config["history_start_param"] not in params:
            params[self.config["history_start_param"]] = f"*-{float(query['range_minutes'])}m"
        elif query.get("range_seconds") not in (None, "") and self.config["history_start_param"] not in params:
            params[self.config["history_start_param"]] = f"*-{float(query['range_seconds'])}s"
        params.setdefault(self.config["history_end_param"], query.get("end_time") or "*")
        if self.config.get("history_style") != "query":
            params.setdefault("mode", self.config.get("history_style"))
        return params

    def _discover_params(self, query: Optional[str], limit: int) -> Dict[str, Any]:
        params = {self.config.get("discover_limit_param", "limit"): int(limit)}
        if query:
            params[self.config.get("discover_query_param", "q")] = str(query)
        return params

    def _build_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_connected()
        path = query.get("path")
        if not path:
            raise ConfigError("path is required for operation=request")
        url = str(path)
        if not url.startswith(("http://", "https://")):
            url = self._absolute_url(self.config["base_url"], str(path))
        return {
            "method": str(query.get("method", "GET")).upper(),
            "url": url,
            "params": self._coerce_optional_mapping(query.get("params"), field="params"),
            "headers": self._coerce_optional_mapping(query.get("headers"), field="headers"),
            "json": query.get("json"),
            "data": query.get("data"),
        }

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Any] = None,
        headers: Optional[Dict[str, Any]] = None,
        json_body: Any = None,
        data: Any = None,
        allowed_statuses: Optional[set[int]] = None,
        operation: str = "request",
        timeout_override: Optional[float] = None,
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
                    timeout=float(timeout_override or self.config.get("read_timeout_seconds", self.timeout_seconds)),
                )
            except requests.exceptions.Timeout as exc:
                raise TransientConnectionError(f"Proficy Historian {operation} timed out", details={"url": url}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError(f"Proficy Historian {operation} connection failed", details={"url": url}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError(f"Proficy Historian TLS/SSL error during {operation}", details={"url": url}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError(f"Proficy Historian client error during {operation}", details={"url": url, "error": str(exc)}) from exc

            if response.status_code in allowed_statuses:
                return response
            self._raise_for_status(response, operation=operation)
            return response

        response, retry_info = self.with_retry(do_request)
        log_event(
            "info",
            "ge_proficy_historian.http.request",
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
            raise AuthError(f"Proficy Historian authentication/authorization failed during {operation}", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError(f"Proficy Historian endpoint/resource not found during {operation}", details=details)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                details["retry_after"] = retry_after
            raise RateLimitError(f"Proficy Historian rate limit during {operation}", details=details)
        if response.status_code in {408, 425, 502, 503, 504}:
            raise TransientConnectionError(f"Proficy Historian transient HTTP error during {operation}", details=details)
        if 400 <= response.status_code < 500:
            raise PermanentConnectionError(f"Proficy Historian client-side HTTP error during {operation}", details=details)
        raise TransientConnectionError(f"Proficy Historian server-side HTTP error during {operation}", details=details)

    def _normalize_response(self, response: requests.Response) -> Any:
        content_type = response.headers.get("Content-Type", "").lower()
        if response.status_code == 204:
            return {"Items": []}
        if "application/json" in content_type or "+json" in content_type:
            try:
                return response.json()
            except ValueError as exc:
                raise ReadError("Proficy Historian returned invalid JSON", details={"url": response.url}) from exc
        text = response.text
        stripped = text.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.loads(stripped)
            except ValueError:
                pass
        return {"records": [{"type": "text", "content": text}], "content_type": content_type or "text/plain"}

    def _normalize_current_record(self, payload: Dict[str, Any], tag: Dict[str, Any]) -> Dict[str, Any]:
        value_obj = payload.get("Value") if isinstance(payload.get("Value"), dict) else payload.get("value") if isinstance(payload.get("value"), dict) else payload
        tag_name = payload.get("TagName") or payload.get("tagName") or payload.get("Name") or payload.get("name") or tag.get("tag_name")
        value = value_obj.get("Value") if isinstance(value_obj, dict) and "Value" in value_obj else value_obj.get("value") if isinstance(value_obj, dict) and "value" in value_obj else payload.get("Value") if not isinstance(payload.get("Value"), dict) else None
        good = value_obj.get("Good") if isinstance(value_obj, dict) else payload.get("Good")
        return {
            "tag_name": tag_name,
            "timestamp": value_obj.get("Timestamp") if isinstance(value_obj, dict) else payload.get("Timestamp"),
            "value": value,
            "quality": payload.get("Quality") or payload.get("quality") or ("good" if good is True else "bad" if good is False else None),
            "good": good,
            "units": payload.get("Units") or payload.get("units") or payload.get("EngineeringUnits"),
        }

    def _normalize_history_records(self, payload: Any, tag: Dict[str, Any]) -> List[Dict[str, Any]]:
        tag_name = None
        if isinstance(payload, dict):
            tag_name = payload.get("TagName") or payload.get("tagName") or payload.get("Name") or payload.get("name")
        tag_name = tag_name or tag.get("tag_name")
        items = self._extract_items(payload)
        if not items and isinstance(payload, dict) and any(key in payload for key in ["Timestamp", "timestamp", "Value", "value"]):
            items = [payload]
        records: List[Dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                records.append({"tag_name": tag_name, "timestamp": None, "value": item, "quality": None})
                continue
            value_obj = item.get("Value") if isinstance(item.get("Value"), dict) else item.get("value") if isinstance(item.get("value"), dict) else item
            value = value_obj.get("Value") if isinstance(value_obj, dict) and "Value" in value_obj else value_obj.get("value") if isinstance(value_obj, dict) and "value" in value_obj else item.get("Value") if not isinstance(item.get("Value"), dict) else None
            good = value_obj.get("Good") if isinstance(value_obj, dict) else item.get("Good")
            records.append({
                "tag_name": item.get("TagName") or item.get("tagName") or tag_name,
                "timestamp": item.get("Timestamp") or item.get("timestamp") or (value_obj.get("Timestamp") if isinstance(value_obj, dict) else None),
                "value": value,
                "quality": item.get("Quality") or item.get("quality") or ("good" if good is True else "bad" if good is False else None),
                "good": good,
                "units": item.get("Units") or item.get("units") or payload.get("Units") if isinstance(payload, dict) else None,
            })
        return records

    def _extract_items(self, payload: Any) -> List[Any]:
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ["Items", "items", "Results", "results", "records", "Rows", "rows", "Tags", "tags", "Data", "data", "Samples", "samples", "Values", "values"]:
                value = payload.get(key)
                if isinstance(value, list):
                    return value
        return []

    def _normalize_discovered_tag(self, item: Any) -> Dict[str, Any]:
        if isinstance(item, dict):
            tag_name = item.get("tagName") or item.get("TagName") or item.get("name") or item.get("Name") or item.get(self.config.get("tag_name_field", "tagName"))
            normalized = dict(item)
            if tag_name not in (None, ""):
                normalized.setdefault("tag_name", str(tag_name))
            return normalized
        return {"tag_name": str(item)}

    def _records_from_payload(self, payload: Any) -> List[dict]:
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            items = self._extract_items(payload)
            if items:
                return [item if isinstance(item, dict) else {"value": item} for item in items]
            return [payload]
        return [{"value": payload}]

    def _dry_run_request_preview(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base_url = self.config.get("base_url") or self._build_base_url(query)
        api_path = self._normalize_api_path(query.get("api_path", self.config.get("api_path", self.DEFAULT_API_PATH)))
        api_root = self._absolute_url(base_url, api_path)
        if query["operation"] == "request":
            path = query.get("path") or "/historian-rest-api/v1/info"
            url = path if str(path).startswith(("http://", "https://")) else self._absolute_url(base_url, str(path))
            return {"method": str(query.get("method", "GET")).upper(), "url": url, "params": query.get("params") or {}}
        first_tag = query.get("targets", [{}])[0].get("tag_name", "{tag_name}")
        if query["operation"] == "current":
            return {
                "method": "GET",
                "url": self._absolute_url(api_root, self._normalize_relative_path((self.config.get("current_value_path_template") if self.config else "/tags/{tag_name}/current").replace("{tag_name}", quote(first_tag, safe="")))),
                "params": query.get("params") or {},
            }
        return {
            "method": "GET",
            "url": self._absolute_url(api_root, self._normalize_relative_path((self.config.get("history_path_template") if self.config else "/tags/{tag_name}/history").replace("{tag_name}", quote(first_tag, safe="")))),
            "params": self._history_params(query, first_tag),
        }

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

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise ConfigError("Connector is not connected")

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
        port = self._coerce_int(config.get("port", 443 if use_tls else 80), field="port", minimum=1, maximum=65535)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}"

    def _normalize_api_path(self, value: Any) -> str:
        text = str(value or self.DEFAULT_API_PATH).strip()
        if not text:
            return self.DEFAULT_API_PATH
        if not text.startswith("/"):
            text = "/" + text
        return text.rstrip("/")

    def _normalize_relative_path(self, value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            raise ConfigError("relative path cannot be empty")
        if text.startswith(("http://", "https://")):
            return text
        if not text.startswith("/"):
            text = "/" + text
        return text

    def _absolute_url(self, base_url: str, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))

    def _tag_template_url(self, template: str, tag_name: str) -> str:
        encoded = quote(str(tag_name), safe="")
        relative = template.replace("{tag_name}", encoded).replace("{tag}", encoded)
        return self._absolute_url(self.config["api_root"], relative)

    def _scalar_fields(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        return {k: v for k, v in payload.items() if isinstance(v, (str, int, float, bool)) or v is None}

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
        sensitive = {"password", "access_token", "token", "api_key", "authorization", "requests_auth"}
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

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


class CanaryHistorianConnector(BaseConnector):
    """Canary Historian connector over the Canary Views Web Read API v2.

    Local scope intentionally covered:
    - Views Read API connectivity and preflight against /getTimeZones
    - current value, raw history and aggregate history through /getTagData2
    - discovery through /browseStatus, /browseNodes and /browseTags
    - optional user token minting through /getUserToken
    - configurable auth transport for apiToken / bearer / userToken

    Explicitly out of scope:
    - Write API / historian writes
    - live streaming token workflows
    - admin/config mutation
    - guarantees about real datasets/tags/permissions on a live server
    """

    connector_id = "canary_historian"
    auth_type = "token"
    category = "scada"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_API_PATH = "/api/v2"
    DEFAULT_PORT_TLS = 55236
    DEFAULT_PORT_PLAIN = 55235
    VALID_AUTH_MODES = {"api_token", "bearer", "user_token", "username_password", "none"}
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
                "timezones_url": normalized["timezones_url"],
                "user_token_url": normalized["user_token_url"],
                "browse_nodes_url": normalized["browse_nodes_url"],
                "browse_tags_url": normalized["browse_tags_url"],
                "browse_status_url": normalized["browse_status_url"],
                "tag_data_url": normalized["tag_data_url"],
                "tag_properties_url": normalized["tag_properties_url"],
                "tag_context_url": normalized["tag_context_url"],
            }
            self.config = normalized
            self.connected = True
            source = self.source(
                host=normalized["base_url"],
                source_type="scada",
                vendor="canary",
                extra={
                    "product": "historian",
                    "transport": "views_read_api",
                    "api_path": normalized["api_path"],
                    "auth_mode": normalized["auth_mode"],
                },
            )
            log_event(
                "info",
                "canary_historian.connect.configured",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
            )

            if not normalized.get("dry_run") and normalized["auth_mode"] == "username_password":
                token_payload = {
                    "username": normalized["username"],
                    "password": normalized["password"],
                    "application": normalized["application"],
                }
                if normalized.get("timezone"):
                    token_payload["timezone"] = normalized["timezone"]
                response = self._request_once(
                    "POST",
                    normalized["user_token_url"],
                    json_body=token_payload,
                    allowed_statuses={200},
                    operation="get_user_token",
                    auth_behavior="none",
                    timeout_override=normalized["connect_timeout_seconds"],
                )
                payload = self._normalize_response(response)
                token = payload.get("userToken")
                if not token:
                    raise AuthError("Canary getUserToken did not return userToken", details={"url": normalized["user_token_url"]})
                self.config["user_token"] = str(token)
                log_event("info", "canary_historian.connect.user_token_ok", connector=self.connector_id)

            if normalized.get("dry_run"):
                return True
            if normalized.get("preflight_on_connect", True):
                self._api_post(
                    normalized["timezones_url"],
                    {},
                    operation="connect_preflight",
                    timeout_override=normalized["connect_timeout_seconds"],
                )
            return True
        except Exception as exc:
            log_event(
                "error",
                "canary_historian.connect.failed",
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
        source = self._last_source or self.source(source_type="scada", vendor="canary", extra={"product": "historian"})
        try:
            effective = self._normalize_query(query)
            if effective.get("dry_run"):
                preview = self._dry_run_request_preview(effective)
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    [{"operation": effective["operation"], "method": preview["method"], "url": preview["url"], "result": "ok"}],
                    {"mode": "dry_run", "operation": effective["operation"], "request": preview},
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
                    auth_behavior=str(request_spec.get("auth_behavior") or "config"),
                )
                payload = self._normalize_response(response)
                records = self._records_from_payload(payload)
                metadata = {
                    "operation": "request",
                    "status_code": response.status_code,
                    "request": self._public_request_spec(request_spec),
                    "record_count": len(records),
                }
                if isinstance(payload, dict) and payload.get("statusCode") not in (None, "Good"):
                    metadata["api_status"] = payload.get("statusCode")
                return self.ok(source, str(effective.get("domain", "raw")), records, metadata, time.time() - start)

            tags = self._resolve_tags_for_read(effective)
            if not tags:
                raise ConfigError("At least one Canary tag is required")

            payload = self._api_post(
                self.client["tag_data_url"],
                self._tag_data_request_body(effective, tags),
                operation="read_tag_data",
            )
            records = self._normalize_tag_data_records(payload)
            errors = self._extract_api_errors(payload)
            metadata = {
                "operation": effective["operation"],
                "requested_tags": len(tags),
                "resolved_tags": list(tags),
                "record_count": len(records),
                "aggregate_name": effective.get("aggregate_name"),
                "aggregate_interval": effective.get("aggregate_interval"),
                "start_time": effective.get("start_time"),
                "end_time": effective.get("end_time"),
                "relative_range": {
                    "hours": effective.get("range_hours"),
                    "minutes": effective.get("range_minutes"),
                    "seconds": effective.get("range_seconds"),
                },
                "tag_resolution": {
                    "path": effective.get("path"),
                    "search": effective.get("search"),
                    "deep": effective.get("deep"),
                    "max_size": effective.get("max_size"),
                    "browse_assisted": bool((effective.get("path") or effective.get("search")) and not effective.get("tags")),
                },
                "request_url": self.client["tag_data_url"],
                "continuation": payload.get("continuation") if isinstance(payload, dict) else None,
                "api_status": payload.get("statusCode") if isinstance(payload, dict) else None,
            }

            elapsed = time.time() - start
            if errors and records:
                return self.partial(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    metadata,
                    elapsed,
                    error={"code": "partial_read", "message": "Canary returned data with one or more API errors", "details": {"errors": errors}},
                )
            if errors and not records:
                first = errors[0]
                return self.fail(source, first.get("message") or "Canary read failed", elapsed, code=first.get("code") or "read_error", details={"errors": errors})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "canary_historian.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="canary", extra={"product": "historian"})
        try:
            self._ensure_connected()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "timezones_url": self.client["timezones_url"],
                        "browse_status_url": self.client["browse_status_url"],
                        "browse_nodes_url": self.client["browse_nodes_url"],
                    }],
                    {"mode": "dry_run", "auth_mode": self.config.get("auth_mode")},
                    time.time() - start,
                )

            timezones = self._api_post(self.client["timezones_url"], {}, operation="test_timezones")
            browse_status = self._api_post(
                self.client["browse_status_url"],
                {"views": self.config.get("views") or []} if self.config.get("views") else {},
                operation="test_browse_status",
            )
            browse_preview = self._api_post(
                self.client["browse_nodes_url"],
                {"path": self.config.get("discover_path", "")},
                operation="test_browse_nodes",
            )
            timezones_list = list(timezones.get("timeZones") or []) if isinstance(timezones, dict) else []
            views_obj = dict(browse_status.get("views") or {}) if isinstance(browse_status, dict) else {}
            nodes_obj = dict(browse_preview.get("nodes") or {}) if isinstance(browse_preview, dict) else {}
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "timezones_count": len(timezones_list),
                    "views_count": len(views_obj),
                    "node_preview_count": len(nodes_obj),
                }],
                {
                    "auth_mode": self.config.get("auth_mode"),
                    "timezones_preview": timezones_list[:5],
                    "views_preview": list(views_obj.keys())[:5],
                    "nodes_preview": list(nodes_obj.keys())[:5],
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="scada", vendor="canary", extra={"product": "historian"})
        items: List[dict] = [{
            "type": "notes",
            "source": source,
            "integration": "canary_views_read_api_v2",
            "relation": [
                "This connector targets Canary Historian through the Canary Views Web Read API v2 surface.",
                "Discovery is browse-oriented: nodes, tags and browse status come from the Views API rather than from a separate historian SDK.",
                "Current and historical data are handled through getTagData2; write/live features are intentionally outside this connector scope.",
            ],
        }]
        if self.config:
            items.append({
                "type": "configuration",
                "source": source,
                "base_url": self.config.get("base_url"),
                "api_root": self.config.get("api_root"),
                "timezones_url": self.config.get("timezones_url"),
                "browse_nodes_url": self.config.get("browse_nodes_url"),
                "browse_tags_url": self.config.get("browse_tags_url"),
                "tag_data_url": self.config.get("tag_data_url"),
                "auth_mode": self.config.get("auth_mode"),
                "verify_tls": self.config.get("verify_tls"),
            })
        if not self.connected or not self.client:
            return items
        if self.config.get("dry_run"):
            items.append({
                "type": "dry_run",
                "source": source,
                "available_operations": ["current", "history", "request"],
                "examples": [
                    {"tag": "{Diagnostics}.Sys.Memory Physical"},
                    {"path": "{Diagnostics}", "search": "Sys.Memory", "max_size": 10},
                ],
            })
            return items
        try:
            browse_status = self._api_post(
                self.client["browse_status_url"],
                {"views": self.config.get("views") or []} if self.config.get("views") else {},
                operation="discover_browse_status",
            )
            browse_nodes = self._api_post(
                self.client["browse_nodes_url"],
                {
                    "path": self.config.get("discover_path", ""),
                    "deep": False,
                },
                operation="discover_browse_nodes",
            )
            browse_tags = self._api_post(
                self.client["browse_tags_url"],
                {
                    "path": self.config.get("discover_path", ""),
                    "search": self.config.get("discover_query", ""),
                    "deep": self.config.get("discover_deep", False),
                    "maxSize": int(self.config.get("discover_max_size", 100)),
                },
                operation="discover_browse_tags",
            )
            nodes = self._normalize_nodes(browse_nodes)
            tags = list(browse_tags.get("tags") or []) if isinstance(browse_tags, dict) else []
            status_views = dict(browse_status.get("views") or {}) if isinstance(browse_status, dict) else {}
            items.append({
                "type": "browse_status",
                "source": source,
                "views": status_views,
                "metadata": {"count": len(status_views)},
            })
            items.append({
                "type": "nodes",
                "source": source,
                "items": nodes[: int(self.config.get("discover_preview_limit", 25))],
                "metadata": {"count": len(nodes)},
            })
            items.append({
                "type": "tags",
                "source": source,
                "items": [{"tag_name": t} for t in tags[: int(self.config.get("discover_preview_limit", 25))]],
                "metadata": {"count": len(tags), "continuation": browse_tags.get("continuation") if isinstance(browse_tags, dict) else None},
            })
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
        normalized["preflight_on_connect"] = self._coerce_bool(normalized.get("preflight_on_connect", True), field="preflight_on_connect")
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 5.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["application"] = str(normalized.get("application") or "trim-connectors")
        normalized["timezone"] = self._optional_string(normalized.get("timezone"))
        normalized["auth_mode"] = str(normalized.get("auth_mode", "api_token" if normalized.get("api_token") or normalized.get("token") else "none")).lower()
        if normalized["auth_mode"] not in self.VALID_AUTH_MODES:
            raise ConfigError("auth_mode must be one of api_token, bearer, user_token, username_password, none")

        headers = self._coerce_mapping(normalized.get("headers"), field="headers")
        headers.setdefault("Accept", "application/json, text/plain;q=0.9, */*;q=0.8")
        headers.setdefault("Content-Type", "application/json")
        if normalized.get("user_agent"):
            headers.setdefault("User-Agent", str(normalized["user_agent"]))
        normalized["headers"] = headers

        input_api_token = normalized.get("api_token") or normalized.get("token") or normalized.get("access_token")
        normalized["api_token"] = None
        normalized["user_token"] = self._optional_string(normalized.get("user_token") or normalized.get("token"))
        normalized["token_transport"] = str(normalized.get("token_transport") or ("header" if normalized["auth_mode"] == "bearer" else "body")).lower()
        if normalized["token_transport"] not in {"body", "header"}:
            raise ConfigError("token_transport must be body or header")

        if normalized["auth_mode"] == "api_token":
            token = input_api_token
            if not token:
                raise ConfigError("api_token or token is required when auth_mode=api_token")
            normalized["api_token"] = str(token)
        elif normalized["auth_mode"] == "bearer":
            token = input_api_token
            if not token:
                raise ConfigError("api_token, access_token or token is required when auth_mode=bearer")
            normalized["api_token"] = str(token)
        elif normalized["auth_mode"] == "user_token":
            token = normalized.get("user_token") or normalized.get("token")
            if not token:
                raise ConfigError("user_token or token is required when auth_mode=user_token")
            normalized["user_token"] = str(token)
        elif normalized["auth_mode"] == "username_password":
            self.require(normalized, ["username", "password"])

        normalized["timezones_url"] = self._absolute_url(normalized["api_root"], "/getTimeZones")
        normalized["user_token_url"] = self._absolute_url(normalized["api_root"], "/getUserToken")
        normalized["browse_nodes_url"] = self._absolute_url(normalized["api_root"], "/browseNodes")
        normalized["browse_tags_url"] = self._absolute_url(normalized["api_root"], "/browseTags")
        normalized["browse_status_url"] = self._absolute_url(normalized["api_root"], "/browseStatus")
        normalized["tag_data_url"] = self._absolute_url(normalized["api_root"], "/getTagData2")
        normalized["tag_properties_url"] = self._absolute_url(normalized["api_root"], "/getTagProperties")
        normalized["tag_context_url"] = self._absolute_url(normalized["api_root"], "/getTagContext")
        normalized["discover_path"] = str(normalized.get("discover_path") or "")
        normalized["discover_query"] = str(normalized.get("discover_query") or "")
        normalized["discover_deep"] = self._coerce_bool(normalized.get("discover_deep", False), field="discover_deep")
        normalized["discover_max_size"] = self._coerce_int(normalized.get("discover_max_size", 100), field="discover_max_size", minimum=1, maximum=10000)
        normalized["discover_preview_limit"] = self._coerce_int(normalized.get("discover_preview_limit", 25), field="discover_preview_limit", minimum=1, maximum=1000)
        normalized["read_max_size"] = self._coerce_int(normalized.get("read_max_size", 1000), field="read_max_size", minimum=1, maximum=100000)
        views = normalized.get("views")
        if views in (None, ""):
            normalized["views"] = []
        elif isinstance(views, list):
            normalized["views"] = [str(v) for v in views if str(v).strip()]
        else:
            raise ConfigError("views must be a list when provided")
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        operation = str(effective.get("operation") or effective.get("mode") or "current").lower()
        if operation not in self.VALID_OPERATIONS:
            raise ConfigError("operation must be one of current, history, request")
        effective["operation"] = operation
        if operation in {"current", "history"}:
            targets = effective.get("tags") or effective.get("tag") or effective.get("tag_names") or effective.get("tag_name")
            if isinstance(targets, str):
                targets = [targets]
            if targets is None:
                targets = []
            if isinstance(targets, dict):
                targets = [targets]
            if not isinstance(targets, list):
                raise ConfigError("tags/tag_names must be a list or string")
            normalized_targets = []
            for item in targets:
                if isinstance(item, dict):
                    name = item.get("tag_name") or item.get("tag") or item.get("name")
                    if name:
                        normalized_targets.append(str(name))
                    continue
                text = str(item).strip()
                if text:
                    normalized_targets.append(text)
            effective["tags"] = normalized_targets
            effective["path"] = str(effective.get("path") or "")
            effective["search"] = str(effective.get("search") or "")
            effective["deep"] = self._coerce_bool(effective.get("deep", False), field="deep")
            effective["max_size"] = self._coerce_int(effective.get("max_size", self.config.get("read_max_size", 1000) if self.config else 1000), field="max_size", minimum=1, maximum=100000)
        if operation == "history" and not any(effective.get(key) not in (None, "") for key in ["start_time", "end_time", "aggregate_name", "range_hours", "range_minutes", "range_seconds"]):
            raise ConfigError("history reads require start_time/end_time, a relative range, or aggregate parameters")
        if effective.get("aggregate_interval") not in (None, ""):
            effective["aggregate_interval"] = str(effective["aggregate_interval"])
        if effective.get("quality") not in (None, "") and not isinstance(effective.get("quality"), list):
            effective["quality"] = [effective.get("quality")]
        if effective.get("quality") is not None and not isinstance(effective.get("quality"), list):
            raise ConfigError("quality must be a list when provided")
        if effective.get("params") is not None and not isinstance(effective.get("params"), dict):
            raise ConfigError("params must be a dictionary")
        if effective.get("headers") is not None and not isinstance(effective.get("headers"), dict):
            raise ConfigError("headers must be a dictionary")
        if effective.get("json") is not None and effective.get("data") is not None:
            raise ConfigError("json and data cannot both be provided")
        return effective

    def _resolve_tags_for_read(self, query: Dict[str, Any]) -> List[str]:
        tags = [str(tag).strip() for tag in query.get("tags", []) if str(tag).strip()]
        deduped = []
        seen = set()
        for tag in tags:
            if tag not in seen:
                deduped.append(tag)
                seen.add(tag)
        if deduped:
            return deduped
        if not query.get("path") and not query.get("search"):
            return []
        payload = self._api_post(
            self.client["browse_tags_url"],
            {
                "path": query.get("path") or "",
                "search": query.get("search") or "",
                "deep": query.get("deep", False),
                "maxSize": int(query.get("max_size") or self.config.get("read_max_size", 1000)),
            },
            operation="resolve_tags_browse",
        )
        return [str(tag) for tag in payload.get("tags") or [] if str(tag).strip()]

    def _tag_data_request_body(self, query: Dict[str, Any], tags: List[str]) -> Dict[str, Any]:
        body: Dict[str, Any] = {"tags": tags, "maxSize": int(query.get("max_size") or self.config.get("read_max_size", 1000))}
        if query.get("timezone") not in (None, ""):
            body["timezone"] = query["timezone"]
        elif self.config.get("timezone"):
            body["timezone"] = self.config["timezone"]
        if query.get("include_quality") not in (None, ""):
            body["includeQuality"] = self._coerce_bool(query["include_quality"], field="include_quality")
        if query.get("quality"):
            body["quality"] = [str(x) for x in query.get("quality")]
        if query.get("continuation") not in (None, ""):
            body["continuation"] = query["continuation"]

        if query["operation"] == "history":
            if query.get("start_time") not in (None, ""):
                body["startTime"] = query["start_time"]
            if query.get("end_time") not in (None, ""):
                body["endTime"] = query["end_time"]
            if query.get("range_hours") not in (None, "") and "startTime" not in body:
                body["startTime"] = f"now-{float(query['range_hours'])}h"
            elif query.get("range_minutes") not in (None, "") and "startTime" not in body:
                body["startTime"] = f"now-{float(query['range_minutes'])}m"
            elif query.get("range_seconds") not in (None, "") and "startTime" not in body:
                body["startTime"] = f"now-{float(query['range_seconds'])}s"
            if query.get("aggregate_name") not in (None, ""):
                body["aggregateName"] = str(query["aggregate_name"])
            if query.get("aggregate_interval") not in (None, ""):
                body["aggregateInterval"] = str(query["aggregate_interval"])
        return body

    def _build_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_connected()
        path = query.get("path")
        if not path:
            raise ConfigError("path is required for operation=request")
        url = str(path)
        if not url.startswith(("http://", "https://")):
            url = self._absolute_url(self.config["base_url"], str(path))
        return {
            "method": str(query.get("method", "POST")).upper(),
            "url": url,
            "params": self._coerce_optional_mapping(query.get("params"), field="params"),
            "headers": self._coerce_optional_mapping(query.get("headers"), field="headers"),
            "json": query.get("json"),
            "data": query.get("data"),
            "auth_behavior": query.get("auth_behavior") or "config",
        }

    def _api_post(self, url: str, body: Dict[str, Any], *, operation: str, timeout_override: Optional[float] = None) -> Dict[str, Any]:
        response = self._request_once(
            "POST",
            url,
            json_body=body,
            allowed_statuses={200},
            operation=operation,
            timeout_override=timeout_override,
        )
        payload = self._normalize_response(response)
        self._raise_for_api_status(payload, operation=operation, url=url)
        return payload if isinstance(payload, dict) else {"data": payload, "statusCode": "Good", "errors": []}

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
        auth_behavior: str = "config",
        timeout_override: Optional[float] = None,
    ):
        allowed_statuses = allowed_statuses or {200}
        session = (self.client or {}).get("session")
        if session is None:
            raise ConfigError("Connector is not configured")

        request_headers = dict(headers or {})
        request_json = self._clone_json_compatible(json_body)
        request_params = params
        if auth_behavior != "none":
            request_json, request_headers = self._apply_auth(request_json, request_headers)

        def do_request():
            try:
                response = session.request(
                    method=method,
                    url=url,
                    params=request_params,
                    headers=request_headers or None,
                    json=request_json,
                    data=data,
                    timeout=float(timeout_override or self.config.get("read_timeout_seconds", self.timeout_seconds)),
                )
            except requests.exceptions.Timeout as exc:
                raise TransientConnectionError(f"Canary {operation} timed out", details={"url": url}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError(f"Canary {operation} connection failed", details={"url": url}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError(f"Canary TLS/SSL error during {operation}", details={"url": url}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError(f"Canary client error during {operation}", details={"url": url, "error": str(exc)}) from exc

            if response.status_code in allowed_statuses:
                return response
            self._raise_for_status(response, operation=operation)
            return response

        response, retry_info = self.with_retry(do_request)
        log_event(
            "info",
            "canary_historian.http.request",
            connector=self.connector_id,
            operation=operation,
            method=method,
            url=url,
            status_code=response.status_code,
            retry=retry_info,
        )
        return response

    def _apply_auth(self, json_body: Any, headers: Dict[str, Any]) -> tuple[Any, Dict[str, Any]]:
        body = self._clone_json_compatible(json_body)
        out_headers = dict(headers or {})
        auth_mode = self.config.get("auth_mode")
        if auth_mode in {"api_token", "bearer"}:
            token = self.config.get("api_token")
            if token:
                if self.config.get("token_transport") == "header" or auth_mode == "bearer":
                    out_headers["Authorization"] = f"Bearer {token}"
                else:
                    if body is None:
                        body = {}
                    if isinstance(body, dict):
                        body.setdefault("apiToken", token)
        elif auth_mode in {"user_token", "username_password"}:
            token = self.config.get("user_token")
            if token:
                if body is None:
                    body = {}
                if isinstance(body, dict):
                    body.setdefault("userToken", token)
        return body, out_headers

    def _raise_for_status(self, response: requests.Response, *, operation: str) -> None:
        details = {
            "status_code": response.status_code,
            "url": response.url,
            "reason": response.reason,
            "response_preview": response.text[:1000] if getattr(response, "text", None) else "",
        }
        if response.status_code in {401, 403}:
            raise AuthError(f"Canary authentication/authorization failed during {operation}", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError(f"Canary endpoint/resource not found during {operation}", details=details)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                details["retry_after"] = retry_after
            raise RateLimitError(f"Canary rate limit during {operation}", details=details)
        if response.status_code in {408, 425, 502, 503, 504}:
            raise TransientConnectionError(f"Canary transient HTTP error during {operation}", details=details)
        if 400 <= response.status_code < 500:
            raise PermanentConnectionError(f"Canary client-side HTTP error during {operation}", details=details)
        raise TransientConnectionError(f"Canary server-side HTTP error during {operation}", details=details)

    def _raise_for_api_status(self, payload: Any, *, operation: str, url: str) -> None:
        if not isinstance(payload, dict):
            return
        status = payload.get("statusCode")
        if status in (None, "Good"):
            return
        details = {"url": url, "status_code": status, "errors": payload.get("errors") or []}
        lowered = str(status).lower()
        if lowered in {"unauthorized", "forbidden", "invalidtoken", "invalid token"}:
            raise AuthError(f"Canary API authentication/authorization failed during {operation}", details=details)
        if lowered in {"badrequest", "bad request", "invalidcontinuation", "invalid continuation"}:
            raise ReadError(f"Canary API rejected request during {operation}", details=details)
        if lowered in {"toomanyrequests", "too many requests"}:
            raise RateLimitError(f"Canary API rate limit during {operation}", details=details)
        if lowered in {"serviceunavailable", "temporarilyunavailable"}:
            raise TransientConnectionError(f"Canary API transient status during {operation}", details=details)
        raise ReadError(f"Canary API returned non-Good status during {operation}: {status}", details=details)

    def _normalize_response(self, response: requests.Response) -> Any:
        content_type = response.headers.get("Content-Type", "").lower()
        if response.status_code == 204:
            return {"statusCode": "Good", "errors": [], "data": {}}
        if "application/json" in content_type or "+json" in content_type:
            try:
                return response.json()
            except ValueError as exc:
                raise ReadError("Canary returned invalid JSON", details={"url": response.url}) from exc
        text = response.text
        stripped = text.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.loads(stripped)
            except ValueError:
                pass
        return {"records": [{"type": "text", "content": text}], "content_type": content_type or "text/plain"}

    def _normalize_tag_data_records(self, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        data = payload.get("data") or {}
        if isinstance(data, list):
            return [item if isinstance(item, dict) else {"value": item} for item in data]
        if not isinstance(data, dict):
            return []
        records: List[Dict[str, Any]] = []
        for tag_name, samples in data.items():
            if not isinstance(samples, list):
                records.append({"tag_name": tag_name, "timestamp": None, "value": samples, "quality_code": None, "quality": None})
                continue
            for sample in samples:
                if isinstance(sample, dict):
                    quality_code = sample.get("q")
                    records.append({
                        "tag_name": tag_name,
                        "timestamp": sample.get("t"),
                        "value": sample.get("v"),
                        "quality_code": quality_code,
                        "quality": self._quality_text(quality_code),
                    })
                else:
                    records.append({"tag_name": tag_name, "timestamp": None, "value": sample, "quality_code": None, "quality": None})
        return records

    def _normalize_nodes(self, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        nodes_obj = payload.get("nodes") or {}
        if not isinstance(nodes_obj, dict):
            return []
        items = []
        for key, value in nodes_obj.items():
            if isinstance(value, dict):
                items.append({
                    "name": key,
                    "full_path": value.get("fullPath") or key,
                    "has_nodes": value.get("hasNodes"),
                    "has_tags": value.get("hasTags"),
                })
            else:
                items.append({"name": key, "full_path": key, "details": value})
        return items

    def _extract_api_errors(self, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        errors = []
        for item in payload.get("errors") or []:
            if isinstance(item, dict):
                message = item.get("message") or item.get("error") or json.dumps(item)
            else:
                message = str(item)
            errors.append({"code": "read_error", "message": message, "details": item if isinstance(item, dict) else {"value": message}})
        return errors

    def _records_from_payload(self, payload: Any) -> List[dict]:
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            if "data" in payload and isinstance(payload.get("data"), dict):
                records = self._normalize_tag_data_records(payload)
                if records:
                    return records
            return [payload]
        return [{"value": payload}]

    def _dry_run_request_preview(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base_url = self.config.get("base_url") or self._build_base_url(query)
        api_path = self._normalize_api_path(query.get("api_path", self.config.get("api_path", self.DEFAULT_API_PATH)))
        api_root = self._absolute_url(base_url, api_path)
        if query["operation"] == "request":
            path = query.get("path") or "/api/v2/getTimeZones"
            url = path if str(path).startswith(("http://", "https://")) else self._absolute_url(base_url, str(path))
            return {"method": str(query.get("method", "POST")).upper(), "url": url, "json": self._sanitize_for_log(query.get("json") or {})}
        if query["operation"] == "current":
            return {"method": "POST", "url": self._absolute_url(api_root, "/getTagData2"), "json": self._tag_data_request_body(query, query.get("tags") or ["{tag_name}"])}
        return {"method": "POST", "url": self._absolute_url(api_root, "/getTagData2"), "json": self._tag_data_request_body(query, query.get("tags") or ["{tag_name}"])}

    def _quality_text(self, quality_code: Any) -> Optional[str]:
        if quality_code is None:
            return None
        try:
            code = int(quality_code)
        except (TypeError, ValueError):
            return str(quality_code)
        if code >= 192:
            return "good"
        if code >= 64:
            return "uncertain"
        return "bad"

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
        port = self._coerce_int(config.get("port", self.DEFAULT_PORT_TLS if use_tls else self.DEFAULT_PORT_PLAIN), field="port", minimum=1, maximum=65535)
        scheme = "https" if use_tls else "http"
        return f"{scheme}://{host}:{port}"

    def _normalize_api_path(self, value: Any) -> str:
        text = str(value or self.DEFAULT_API_PATH).strip()
        if not text:
            return self.DEFAULT_API_PATH
        if not text.startswith("/"):
            text = "/" + text
        return text.rstrip("/")

    def _absolute_url(self, base_url: str, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))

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
        sensitive = {"password", "api_token", "token", "user_token", "access_token", "authorization", "apiToken", "userToken"}
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                output[key] = "***" if str(key).lower() in {k.lower() for k in sensitive} and item else self._sanitize_for_log(item)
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

    def _clone_json_compatible(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._clone_json_compatible(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._clone_json_compatible(v) for v in value]
        return value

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

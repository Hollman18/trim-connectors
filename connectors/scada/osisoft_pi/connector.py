from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple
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


class OsisoftPiConnector(BaseConnector):
    """OSIsoft PI / AVEVA PI connector over PI Web API.

    Local scope covered:
    - PI Web API connectivity and preflight against /system
    - current values through /streams/*/value or /streamsets/value
    - historical/recorded values through /streams/*/recorded or /streamsets/recorded
    - discovery of configured Data Archive and AF servers through /dataservers and /assetservers
    - optional search via /search/query
    - path -> WebId resolution for PI Points and AF Attributes

    Real-environment dependency that intentionally remains external:
    - a reachable PI Web API deployment
    - valid credentials / integrated auth environment
    - real PI Data Archive / AF content
    """

    connector_id = "osisoft_pi"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_WEB_API_PATH = "/piwebapi"
    VALID_AUTH_MODES = {"basic", "bearer", "none", "cookie", "kerberos", "ntlm"}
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
            if normalized.get("cookie_header"):
                session.headers["Cookie"] = normalized["cookie_header"]

            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            self.client = {
                "session": session,
                "base_url": normalized["base_url"],
                "system_url": normalized["system_url"],
                "dataservers_url": normalized["dataservers_url"],
                "assetservers_url": normalized["assetservers_url"],
                "search_url": normalized["search_url"],
                "points_url": normalized["points_url"],
                "attributes_url": normalized["attributes_url"],
                "streams_url": normalized["streams_url"],
                "streamsets_url": normalized["streamsets_url"],
            }
            self.config = normalized
            source = self.source(
                host=normalized["base_url"],
                source_type="scada",
                vendor="osisoft_aveva",
                extra={
                    "product": "pi_system",
                    "web_api_path": normalized["web_api_path"],
                    "auth_mode": normalized["auth_mode"],
                },
            )
            log_event(
                "info",
                "osisoft_pi.connect.configured",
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
                    normalized["system_url"],
                    allowed_statuses={200},
                    operation="connect_preflight",
                    timeout_override=normalized["connect_timeout_seconds"],
                )
                log_event(
                    "info",
                    "osisoft_pi.connect.preflight_ok",
                    connector=self.connector_id,
                    status_code=response.status_code,
                    url=normalized["system_url"],
                )
            return True
        except Exception as exc:
            log_event(
                "error",
                "osisoft_pi.connect.failed",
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
        source = self._last_source or self.source(source_type="scada", vendor="osisoft_aveva", extra={"product": "pi_system"})
        try:
            effective = self._normalize_query(query)
            if effective.get("dry_run"):
                request_preview = self._dry_run_request_preview(effective)
                metadata = {
                    "mode": "dry_run",
                    "operation": effective["operation"],
                    "request": request_preview,
                    "target_summary": self._target_summary(effective.get("targets", [])),
                    "scope": self._scope_metadata(),
                }
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    [{"operation": effective["operation"], "url": request_preview.get("url"), "method": request_preview.get("method"), "result": "ok"}],
                    metadata,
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
                        "content_type": response.headers.get("Content-Type"),
                        "request": self._public_request_spec(request_spec),
                        "record_count": len(records),
                        "scope": self._scope_metadata(),
                    },
                    time.time() - start,
                )

            requested_targets = list(effective.get("targets", []))
            targets, issues = self._resolve_targets(effective)
            if not targets:
                if issues:
                    first = issues[0]["error"]
                    return self.fail(source, first["message"], time.time() - start, code=first["code"], details={"issues": issues})
                raise ReadError("No PI targets could be resolved")

            if effective["operation"] == "current":
                records, read_issues = self._read_current_targets(targets, effective)
            else:
                records, read_issues = self._read_history_targets(targets, effective)
            issues.extend(read_issues)

            metadata = {
                "operation": effective["operation"],
                "requested_targets": len(requested_targets),
                "resolved_targets": len(targets),
                "record_count": len(records),
                "failed_targets": len({issue.get('target') for issue in issues if issue.get('target')}),
                "target_summary": self._target_summary(requested_targets),
                "resolved_target_preview": self._resolved_target_preview(targets),
                "scope": self._scope_metadata(),
            }
            if effective["operation"] == "history":
                metadata["time_window"] = self._history_window_metadata(effective)
            if effective.get("search_mode"):
                metadata["search_mode"] = effective["search_mode"]
            if issues:
                metadata["issues"] = issues

            elapsed = time.time() - start
            if issues and records:
                return self.partial(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    metadata,
                    elapsed,
                    error={"code": "partial_read", "message": "Some PI items could not be resolved or read", "details": {"issues": issues}},
                )
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "osisoft_pi.read.failed",
                connector=self.connector_id,
                source=source,
                error=error_payload,
                query=self._sanitize_for_log(dict(query or {})),
            )
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="osisoft_aveva", extra={"product": "pi_system"})
        try:
            self._ensure_connected()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "system_url": self.client["system_url"],
                        "dataservers_url": self.client["dataservers_url"],
                        "assetservers_url": self.client["assetservers_url"],
                    }],
                    {
                        "mode": "dry_run",
                        "auth_mode": self.config.get("auth_mode"),
                        "scope": self._scope_metadata(),
                        "endpoint_checks": self._endpoint_check_plan(),
                    },
                    time.time() - start,
                )

            system_response = self._request_once("GET", self.client["system_url"], allowed_statuses={200}, operation="system_test")
            system_payload = self._normalize_response(system_response)

            dataserver_response = self._request_once("GET", self.client["dataservers_url"], allowed_statuses={200}, operation="dataservers_test")
            dataservers_payload = self._normalize_response(dataserver_response)
            dataservers = self._extract_items(dataservers_payload)

            assetserver_count = None
            assetservers: List[Any] = []
            assetservers_warning: Optional[dict] = None
            try:
                assetserver_response = self._request_once("GET", self.client["assetservers_url"], allowed_statuses={200}, operation="assetservers_test")
                assetservers_payload = self._normalize_response(assetserver_response)
                assetservers = self._extract_items(assetservers_payload)
                assetserver_count = len(assetservers)
            except Exception as exc:
                assetservers_warning = self._error_payload(exc)
                log_event("warning", "osisoft_pi.test.assetservers_skipped", connector=self.connector_id, error=str(exc))

            system_fields = self._scalar_fields(system_payload)
            record = {
                "test": "connected",
                "system_url": self.client["system_url"],
                "dataserver_count": len(dataservers),
                "assetserver_count": assetserver_count,
                "system_status": system_fields.get("Status") or system_fields.get("status"),
                "product_version": system_fields.get("ProductVersion") or system_fields.get("Version"),
            }
            metadata = {
                "auth_mode": self.config.get("auth_mode"),
                "pi_web_api_instance": system_fields,
                "dataservers_preview": dataservers[:5],
                "assetservers_preview": assetservers[:5],
                "endpoint_checks": self._endpoint_check_results(
                    system_status=system_response.status_code,
                    dataserver_status=dataserver_response.status_code,
                    assetserver_ok=assetserver_count is not None,
                    assetserver_warning=assetservers_warning,
                ),
                "scope": self._scope_metadata(),
            }
            return self.ok(source, "raw", [record], metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="scada", vendor="osisoft_aveva", extra={"product": "pi_system"})
        items: List[dict] = [
            {
                "type": "notes",
                "source": source,
                "integration": "pi_web_api",
                "relation": [
                    "PI Web API is the realistic northbound integration layer for PI Data Archive and AF from this connector runtime.",
                    "Current values are exposed via streams/streamsets value endpoints; historical series are exposed via recorded endpoints.",
                    "Discovery can enumerate Data Servers, AF Servers, and optionally search/query results, but the real asset/tag landscape still depends on the deployed PI content.",
                ],
            },
            {
                "type": "capabilities",
                "source": source,
                "operations": ["connect", "test", "read", "discover"],
                "read_operations": ["current", "history", "request"],
                "target_kinds": ["pi_point_path", "af_attribute_path", "web_id"],
                "scope": self._scope_metadata(),
            },
        ]
        if self.config:
            items.append(
                {
                    "type": "configuration",
                    "source": source,
                    "base_url": self.config.get("base_url"),
                    "system_url": self.config.get("system_url"),
                    "dataservers_url": self.config.get("dataservers_url"),
                    "assetservers_url": self.config.get("assetservers_url"),
                    "search_url": self.config.get("search_url"),
                    "auth_mode": self.config.get("auth_mode"),
                    "verify_tls": self.config.get("verify_tls"),
                    "dry_run": self.config.get("dry_run", False),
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
                        {"kind": "pi_point", "path": "\\\\PISRV01\\sinusoid"},
                        {"kind": "af_attribute", "path": "\\\\AFSRV01\\PlantDB\\Area A\\Pump 01|Speed"},
                    ],
                }
            )
            return items
        try:
            dataservers_payload = self._normalize_response(self._request_once("GET", self.client["dataservers_url"], allowed_statuses={200}, operation="discover_dataservers"))
            assetservers_payload = self._normalize_response(self._request_once("GET", self.client["assetservers_url"], allowed_statuses={200}, operation="discover_assetservers"))
            dataservers = self._extract_items(dataservers_payload)
            assetservers = self._extract_items(assetservers_payload)
            items.append({
                "type": "servers",
                "source": source,
                "dataservers": dataservers[: int(self.config.get("discover_preview_limit", 25))],
                "assetservers": assetservers[: int(self.config.get("discover_preview_limit", 25))],
                "metadata": {"dataserver_count": len(dataservers), "assetserver_count": len(assetservers), "preview_limit": int(self.config.get("discover_preview_limit", 25))},
            })

            query = self.config.get("discover_query")
            if query:
                response = self._request_once(
                    "GET",
                    self.client["search_url"],
                    params={"q": str(query), "maxCount": int(self.config.get("discover_search_max_count", 25))},
                    allowed_statuses={200},
                    operation="discover_search",
                )
                payload = self._normalize_response(response)
                results = self._extract_items(payload)
                items.append({
                    "type": "search",
                    "source": source,
                    "query": query,
                    "results": results[: int(self.config.get("discover_preview_limit", 25))],
                    "metadata": {"count": len(results), "max_count": int(self.config.get("discover_search_max_count", 25))},
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["base_url"] = self._build_base_url(normalized)
        normalized["web_api_path"] = self._normalize_web_api_path(normalized.get("web_api_path", self.DEFAULT_WEB_API_PATH))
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
            raise ConfigError("auth_mode must be one of basic, bearer, none, cookie, kerberos, ntlm")

        headers = self._coerce_mapping(normalized.get("headers"), field="headers")
        headers.setdefault("Accept", "application/json, text/plain;q=0.9, */*;q=0.8")
        if normalized.get("user_agent"):
            headers.setdefault("User-Agent", str(normalized["user_agent"]))
        normalized["headers"] = headers

        normalized["requests_auth"] = None
        normalized["bearer_token"] = None
        normalized["cookie_header"] = None

        if normalized["auth_mode"] == "basic":
            self.require(normalized, ["username", "password"])
            normalized["requests_auth"] = (str(normalized["username"]), str(normalized["password"]))
        elif normalized["auth_mode"] == "bearer":
            token = normalized.get("access_token") or normalized.get("token")
            if not token:
                raise ConfigError("access_token or token is required when auth_mode=bearer")
            normalized["bearer_token"] = str(token)
        elif normalized["auth_mode"] == "cookie":
            cookie = normalized.get("session_cookie") or normalized.get("cookie")
            if not cookie:
                raise ConfigError("session_cookie or cookie is required when auth_mode=cookie")
            normalized["cookie_header"] = str(cookie)
        elif normalized["auth_mode"] == "kerberos":
            try:
                from requests_kerberos import HTTPKerberosAuth, OPTIONAL  # type: ignore
            except Exception as exc:
                raise ConfigError("requests-kerberos is required when auth_mode=kerberos") from exc
            normalized["requests_auth"] = HTTPKerberosAuth(mutual_authentication=OPTIONAL)
        elif normalized["auth_mode"] == "ntlm":
            ntlm_username = normalized.get("ntlm_username") or normalized.get("username")
            ntlm_password = normalized.get("ntlm_password") or normalized.get("password")
            if not ntlm_username or not ntlm_password:
                raise ConfigError("username/password or ntlm_username/ntlm_password are required when auth_mode=ntlm")
            try:
                from requests_ntlm import HttpNtlmAuth  # type: ignore
            except Exception as exc:
                raise ConfigError("requests-ntlm is required when auth_mode=ntlm") from exc
            normalized["requests_auth"] = HttpNtlmAuth(str(ntlm_username), str(ntlm_password))

        api_root = self._absolute_url(normalized["base_url"], normalized["web_api_path"])
        normalized["system_url"] = self._absolute_url(api_root, "/system")
        normalized["dataservers_url"] = self._absolute_url(api_root, "/dataservers")
        normalized["assetservers_url"] = self._absolute_url(api_root, "/assetservers")
        normalized["search_url"] = self._absolute_url(api_root, "/search/query")
        normalized["points_url"] = self._absolute_url(api_root, "/points")
        normalized["attributes_url"] = self._absolute_url(api_root, "/attributes")
        normalized["streams_url"] = self._absolute_url(api_root, "/streams")
        normalized["streamsets_url"] = self._absolute_url(api_root, "/streamsets")
        normalized["discover_preview_limit"] = self._coerce_int(normalized.get("discover_preview_limit", 25), field="discover_preview_limit", minimum=1, maximum=200)
        normalized["discover_search_max_count"] = self._coerce_int(normalized.get("discover_search_max_count", 25), field="discover_search_max_count", minimum=1, maximum=1000)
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
                targets = effective.get("paths") or effective.get("path") or effective.get("web_ids") or effective.get("web_id")
            if isinstance(targets, str):
                targets = [targets]
            if targets is None:
                raise ConfigError("targets/paths/path/web_ids/web_id is required for current/history reads")
            if not isinstance(targets, list):
                raise ConfigError("targets/paths/web_ids must be a list or string")
            normalized_targets = []
            for item in targets:
                if isinstance(item, dict):
                    normalized_targets.append(dict(item))
                    continue
                text = str(item).strip()
                if not text:
                    continue
                if self._looks_like_web_id(text):
                    normalized_targets.append({"web_id": text, "target": text, "resource_type": "webid"})
                else:
                    normalized_targets.append({"path": text, "target": text, "resource_type": str(effective.get("resource_type") or self._infer_resource_type(text))})
            if not normalized_targets:
                raise ConfigError("At least one non-empty PI target is required")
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

    def _resolve_targets(self, query: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        resolved: List[Dict[str, Any]] = []
        issues: List[Dict[str, Any]] = []
        for item in query.get("targets", []):
            try:
                if item.get("web_id"):
                    resolved.append({
                        "web_id": str(item["web_id"]),
                        "target": item.get("target") or item.get("web_id"),
                        "requested_target": item.get("target") or item.get("web_id"),
                        "resource_type": item.get("resource_type", "webid"),
                        "resolution_method": "direct_web_id",
                    })
                    continue
                path = str(item.get("path") or "").strip()
                if not path:
                    raise ConfigError("Target path is empty")
                resource_type = str(item.get("resource_type") or self._infer_resource_type(path))
                web_id = self._resolve_path_to_web_id(path, resource_type=resource_type)
                resolved.append({
                    "web_id": web_id,
                    "path": path,
                    "target": item.get("target") or path,
                    "requested_target": item.get("target") or path,
                    "resource_type": resource_type,
                    "resolution_method": "path_lookup",
                })
            except Exception as exc:
                issues.append({"stage": "resolve", "target": item.get("target") or item.get("path") or item.get("web_id"), "error": self._error_payload(exc)})
        return resolved, issues

    def _resolve_path_to_web_id(self, path: str, *, resource_type: str) -> str:
        if resource_type == "attribute":
            endpoint = self.client["attributes_url"]
            operation = "resolve_attribute"
        elif resource_type == "point":
            endpoint = self.client["points_url"]
            operation = "resolve_point"
        else:
            raise ConfigError("resource_type must be point, attribute or webid")
        response = self._request_once(
            "GET",
            endpoint,
            params={"path": path, "selectedFields": "WebId;Name;Path;Links.Self"},
            allowed_statuses={200},
            operation=operation,
        )
        payload = self._normalize_response(response)
        web_id = payload.get("WebId") or payload.get("WebID")
        if not web_id:
            raise ReadError(f"PI Web API did not return a WebId for path: {path}")
        return str(web_id)

    def _read_current_targets(self, targets: List[Dict[str, Any]], query: Dict[str, Any]) -> Tuple[List[dict], List[dict]]:
        if len(targets) == 1:
            target = targets[0]
            try:
                response = self._request_once(
                    "GET",
                    self._absolute_url(self.client["streams_url"], f"/{target['web_id']}/value"),
                    params=self._current_params(query),
                    allowed_statuses={200},
                    operation="read_current",
                )
                payload = self._normalize_response(response)
                return [self._normalize_current_record(payload, target)], []
            except Exception as exc:
                return [], [{"stage": "read", "target": target.get("target"), "error": self._error_payload(exc)}]

        web_ids = [target["web_id"] for target in targets]
        try:
            response = self._request_once(
                "GET",
                self._absolute_url(self.client["streamsets_url"], "/value"),
                params=self._with_multi_webids(self._current_params(query), web_ids),
                allowed_statuses={200},
                operation="read_current_streamset",
            )
            payload = self._normalize_response(response)
            records = self._normalize_streamset_current_records(payload, targets)
            returned_ids = {str(record.get("web_id")) for record in records if record.get("web_id")}
            issues = self._missing_streamset_target_issues(targets, returned_ids, stage="read")
            return records, issues
        except Exception as exc:
            issues = []
            records = []
            for target in targets:
                single_records, single_issues = self._read_current_targets([target], query)
                records.extend(single_records)
                issues.extend(single_issues)
            if not records and not issues:
                issues.append({"stage": "read", "target": None, "error": self._error_payload(exc)})
            return records, issues

    def _read_history_targets(self, targets: List[Dict[str, Any]], query: Dict[str, Any]) -> Tuple[List[dict], List[dict]]:
        if len(targets) == 1:
            target = targets[0]
            try:
                response = self._request_once(
                    "GET",
                    self._absolute_url(self.client["streams_url"], f"/{target['web_id']}/recorded"),
                    params=self._history_params(query),
                    allowed_statuses={200},
                    operation="read_history",
                )
                payload = self._normalize_response(response)
                return self._normalize_history_records(payload, target), []
            except Exception as exc:
                return [], [{"stage": "read", "target": target.get("target"), "error": self._error_payload(exc)}]

        web_ids = [target["web_id"] for target in targets]
        try:
            response = self._request_once(
                "GET",
                self._absolute_url(self.client["streamsets_url"], "/recorded"),
                params=self._with_multi_webids(self._history_params(query), web_ids),
                allowed_statuses={200},
                operation="read_history_streamset",
            )
            payload = self._normalize_response(response)
            records = self._normalize_streamset_history_records(payload, targets)
            returned_ids = {str(record.get("web_id")) for record in records if record.get("web_id")}
            issues = self._missing_streamset_target_issues(targets, returned_ids, stage="read")
            return records, issues
        except Exception:
            issues = []
            records = []
            for target in targets:
                single_records, single_issues = self._read_history_targets([target], query)
                records.extend(single_records)
                issues.extend(single_issues)
            return records, issues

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
                raise TransientConnectionError(f"PI Web API {operation} timed out", details={"url": url}) from exc
            except requests.exceptions.ConnectionError as exc:
                raise TransientConnectionError(f"PI Web API {operation} connection failed", details={"url": url}) from exc
            except requests.exceptions.SSLError as exc:
                raise PermanentConnectionError(f"PI Web API TLS/SSL error during {operation}", details={"url": url}) from exc
            except requests.RequestException as exc:
                raise PermanentConnectionError(f"PI Web API client error during {operation}", details={"url": url, "error": str(exc)}) from exc

            if response.status_code in allowed_statuses:
                return response
            self._raise_for_status(response, operation=operation)
            return response

        response, retry_info = self.with_retry(do_request)
        log_event(
            "info",
            "osisoft_pi.http.request",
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
            raise AuthError(f"PI Web API authentication/authorization failed during {operation}", details=details)
        if response.status_code == 404:
            raise PermanentConnectionError(f"PI Web API endpoint/resource not found during {operation}", details=details)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                details["retry_after"] = retry_after
            raise RateLimitError(f"PI Web API rate limit during {operation}", details=details)
        if response.status_code in {408, 425, 502, 503, 504}:
            raise TransientConnectionError(f"PI Web API transient HTTP error during {operation}", details=details)
        if 400 <= response.status_code < 500:
            raise PermanentConnectionError(f"PI Web API client-side HTTP error during {operation}", details=details)
        raise TransientConnectionError(f"PI Web API server-side HTTP error during {operation}", details=details)

    def _normalize_response(self, response: requests.Response) -> Any:
        content_type = response.headers.get("Content-Type", "").lower()
        if response.status_code == 204:
            return {"Items": []}
        if "application/json" in content_type or "+json" in content_type:
            try:
                return response.json()
            except ValueError as exc:
                raise ReadError("PI Web API returned invalid JSON", details={"url": response.url}) from exc
        text = response.text
        stripped = text.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.loads(stripped)
            except ValueError:
                pass
        return {"records": [{"type": "text", "content": text}], "content_type": content_type or "text/plain"}

    def _normalize_current_record(self, payload: Dict[str, Any], target: Dict[str, Any]) -> Dict[str, Any]:
        value_obj = payload.get("Value") if isinstance(payload.get("Value"), dict) else payload
        good = value_obj.get("Good")
        return {
            "web_id": payload.get("WebId") or payload.get("WebID") or target.get("web_id"),
            "path": target.get("path") or payload.get("Path") or payload.get("Name") or target.get("target"),
            "name": payload.get("Name"),
            "target": target.get("target"),
            "requested_target": target.get("requested_target") or target.get("target"),
            "resource_type": target.get("resource_type"),
            "resolution_method": target.get("resolution_method"),
            "timestamp": value_obj.get("Timestamp") or payload.get("Timestamp"),
            "value": value_obj.get("Value"),
            "good": good,
            "questionable": value_obj.get("Questionable"),
            "substituted": value_obj.get("Substituted"),
            "quality": "good" if good is True else "bad" if good is False else None,
            "units_abbreviation": payload.get("UnitsAbbreviation"),
        }

    def _normalize_history_records(self, payload: Dict[str, Any], target: Dict[str, Any]) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        for item in self._extract_items(payload):
            if not isinstance(item, dict):
                continue
            records.append({
                "web_id": payload.get("WebId") or payload.get("WebID") or target.get("web_id"),
                "path": target.get("path") or payload.get("Path") or target.get("target"),
                "name": payload.get("Name"),
                "target": target.get("target"),
                "requested_target": target.get("requested_target") or target.get("target"),
                "resource_type": target.get("resource_type"),
                "resolution_method": target.get("resolution_method"),
                "timestamp": item.get("Timestamp"),
                "value": item.get("Value"),
                "good": item.get("Good"),
                "questionable": item.get("Questionable"),
                "substituted": item.get("Substituted"),
                "quality": "good" if item.get("Good") is True else "bad" if item.get("Good") is False else None,
            })
        return records

    def _normalize_streamset_current_records(self, payload: Dict[str, Any], targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        target_map = {str(item.get("web_id")): item for item in targets}
        records: List[Dict[str, Any]] = []
        for item in self._extract_items(payload):
            if not isinstance(item, dict):
                continue
            web_id = str(item.get("WebId") or item.get("WebID") or "")
            target = target_map.get(web_id, {"web_id": web_id})
            records.append(self._normalize_current_record(item, target))
        return records

    def _normalize_streamset_history_records(self, payload: Dict[str, Any], targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        target_map = {str(item.get("web_id")): item for item in targets}
        records: List[Dict[str, Any]] = []
        for stream in self._extract_items(payload):
            if not isinstance(stream, dict):
                continue
            web_id = str(stream.get("WebId") or stream.get("WebID") or "")
            target = target_map.get(web_id, {"web_id": web_id})
            records.extend(self._normalize_history_records(stream, target))
        return records

    def _records_from_payload(self, payload: Any) -> List[dict]:
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            items = self._extract_items(payload)
            if items:
                return [item if isinstance(item, dict) else {"value": item} for item in items]
            return [payload]
        return [{"value": payload}]

    def _extract_items(self, payload: Any) -> List[Any]:
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ["Items", "items", "Results", "results", "records", "Rows", "rows"]:
                value = payload.get(key)
                if isinstance(value, list):
                    return value
        return []

    def _current_params(self, query: Dict[str, Any]) -> Dict[str, Any]:
        params: Dict[str, Any] = {}
        if query.get("time") not in (None, ""):
            params["time"] = query["time"]
        if query.get("selected_fields") not in (None, ""):
            params["selectedFields"] = query["selected_fields"]
        return params

    def _history_params(self, query: Dict[str, Any]) -> Dict[str, Any]:
        params: Dict[str, Any] = {}
        if query.get("start_time") not in (None, ""):
            params["startTime"] = query["start_time"]
        if query.get("end_time") not in (None, ""):
            params["endTime"] = query["end_time"]
        if query.get("boundary_type") not in (None, ""):
            params["boundaryType"] = query["boundary_type"]
        if query.get("max_count") not in (None, ""):
            params["maxCount"] = int(query["max_count"])
        if query.get("include_filtered_values") not in (None, ""):
            params["includeFilteredValues"] = self._coerce_bool(query["include_filtered_values"], field="include_filtered_values")
        if query.get("selected_fields") not in (None, ""):
            params["selectedFields"] = query["selected_fields"]
        if query.get("range_hours") not in (None, "") and "startTime" not in params:
            params["startTime"] = f"*-{float(query['range_hours'])}h"
        elif query.get("range_minutes") not in (None, "") and "startTime" not in params:
            params["startTime"] = f"*-{float(query['range_minutes'])}m"
        elif query.get("range_seconds") not in (None, "") and "startTime" not in params:
            params["startTime"] = f"*-{float(query['range_seconds'])}s"
        params.setdefault("endTime", query.get("end_time") or "*")
        return params

    def _with_multi_webids(self, params: Dict[str, Any], web_ids: List[str]) -> List[Tuple[str, Any]]:
        output: List[Tuple[str, Any]] = list(params.items())
        for web_id in web_ids:
            output.append(("webId", web_id))
        return output

    def _dry_run_request_preview(self, query: Dict[str, Any]) -> Dict[str, Any]:
        base_url = self.config.get("base_url") or self._build_base_url(query)
        web_api_path = self._normalize_web_api_path(query.get("web_api_path", self.config.get("web_api_path", self.DEFAULT_WEB_API_PATH)))
        api_root = self._absolute_url(base_url, web_api_path)
        if query["operation"] == "request":
            path = query.get("path") or "/piwebapi/system"
            url = path if str(path).startswith(("http://", "https://")) else self._absolute_url(base_url, str(path))
            return {"method": str(query.get("method", "GET")).upper(), "url": url, "params": query.get("params") or {}}
        if query["operation"] == "current":
            path = "/streamsets/value" if len(query.get("targets", [])) > 1 else "/streams/{webId}/value"
            return {"method": "GET", "url": self._absolute_url(api_root, path), "params": self._current_params(query)}
        path = "/streamsets/recorded" if len(query.get("targets", [])) > 1 else "/streams/{webId}/recorded"
        return {"method": "GET", "url": self._absolute_url(api_root, path), "params": self._history_params(query)}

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

    def _normalize_web_api_path(self, value: Any) -> str:
        text = str(value or self.DEFAULT_WEB_API_PATH).strip()
        if not text:
            return self.DEFAULT_WEB_API_PATH
        if not text.startswith("/"):
            text = "/" + text
        return text.rstrip("/")

    def _absolute_url(self, base_url: str, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))

    def _looks_like_web_id(self, value: str) -> bool:
        text = value.strip()
        if not text:
            return False
        if text.startswith(("F1", "P1", "A0", "I1", "E0", "D0")) and "\\" not in text and "/" not in text and "|" not in text:
            return True
        return False

    def _infer_resource_type(self, path: str) -> str:
        return "attribute" if "|" in str(path) else "point"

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
        sensitive = {"password", "access_token", "token", "session_cookie", "cookie", "authorization", "requests_auth", "ntlm_password"}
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

    def _target_summary(self, targets: List[Dict[str, Any]]) -> Dict[str, Any]:
        summary = {"count": len(targets), "resource_types": {}, "targets_preview": []}
        for item in targets:
            resource_type = str(item.get("resource_type") or "unknown")
            summary["resource_types"][resource_type] = summary["resource_types"].get(resource_type, 0) + 1
            if len(summary["targets_preview"]) < 10:
                summary["targets_preview"].append(item.get("target") or item.get("path") or item.get("web_id"))
        return summary

    def _resolved_target_preview(self, targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        preview: List[Dict[str, Any]] = []
        for target in targets[:10]:
            preview.append({
                "target": target.get("target"),
                "path": target.get("path"),
                "web_id": target.get("web_id"),
                "resource_type": target.get("resource_type"),
                "resolution_method": target.get("resolution_method"),
            })
        return preview

    def _history_window_metadata(self, query: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "start_time": query.get("start_time") or self._relative_range_label(query),
            "end_time": query.get("end_time") or "*",
            "boundary_type": query.get("boundary_type"),
            "max_count": query.get("max_count"),
            "include_filtered_values": query.get("include_filtered_values"),
        }

    def _relative_range_label(self, query: Dict[str, Any]) -> Optional[str]:
        if query.get("range_hours") not in (None, ""):
            return f"*-{float(query['range_hours'])}h"
        if query.get("range_minutes") not in (None, ""):
            return f"*-{float(query['range_minutes'])}m"
        if query.get("range_seconds") not in (None, ""):
            return f"*-{float(query['range_seconds'])}s"
        return None

    def _missing_streamset_target_issues(self, targets: List[Dict[str, Any]], returned_ids: set[str], *, stage: str) -> List[Dict[str, Any]]:
        issues: List[Dict[str, Any]] = []
        for target in targets:
            web_id = str(target.get("web_id") or "")
            if web_id and web_id not in returned_ids:
                issues.append({
                    "stage": stage,
                    "target": target.get("target") or target.get("path") or web_id,
                    "error": {
                        "code": "read_error",
                        "message": "PI Web API streamset response omitted one requested target",
                        "details": {
                            "web_id": web_id,
                            "resource_type": target.get("resource_type"),
                        },
                    },
                })
        return issues

    def _endpoint_check_plan(self) -> List[Dict[str, Any]]:
        return [
            {"name": "system", "method": "GET", "url": self.client["system_url"]},
            {"name": "dataservers", "method": "GET", "url": self.client["dataservers_url"]},
            {"name": "assetservers", "method": "GET", "url": self.client["assetservers_url"]},
        ]

    def _endpoint_check_results(
        self,
        *,
        system_status: int,
        dataserver_status: int,
        assetserver_ok: bool,
        assetserver_warning: Optional[dict],
    ) -> List[Dict[str, Any]]:
        checks = [
            {"name": "system", "method": "GET", "url": self.client["system_url"], "status": "ok", "http_status": system_status},
            {"name": "dataservers", "method": "GET", "url": self.client["dataservers_url"], "status": "ok", "http_status": dataserver_status},
        ]
        assetserver_check = {"name": "assetservers", "method": "GET", "url": self.client["assetservers_url"]}
        if assetserver_ok:
            assetserver_check.update({"status": "ok", "http_status": 200})
        else:
            assetserver_check.update({"status": "warning", "warning": assetserver_warning or {"message": "assetservers check was skipped"}})
        checks.append(assetserver_check)
        return checks

    def _scope_metadata(self) -> Dict[str, Any]:
        return {
            "integration": "pi_web_api",
            "product": self._last_source.get("product") or "pi_system",
            "web_api_path": self.config.get("web_api_path"),
            "auth_mode": self.config.get("auth_mode"),
        }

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

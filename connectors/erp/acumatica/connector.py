from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import requests

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import AuthError, ConfigError, DiscoverError, PermanentConnectionError, RateLimitError, ReadError, TransientConnectionError
from core.logging import log_event


class AcumaticaConnector(BaseConnector):
    """Acumatica runtime-facing connector using the REST contract-based API and OData.

    Honest scope:
    - Session-based login through /entity/auth/login.
    - Read-only GET access to Acumatica entity endpoints and OData endpoints.
    - Endpoint/schema-ish discovery where the tenant exposes it.
    - Profiles, dry-run, metadata traces and guardrails blocking accidental mutation.

    Explicitly out of scope:
    - Mutating operations by default.
    - Fake validation of tenant-specific entities/fields/contracts not present locally.
    - SOAP, import scenarios or every Acumatica customization pattern.
    """

    connector_id = "acumatica"
    auth_type = "credentials"
    category = "erp"
    timeout_seconds = 20
    max_retries = 3
    DEFAULT_ENTITY_PATH = "/entity"
    DEFAULT_ODATA_PATH = "/odata"
    REDACTED_KEYS = {"authorization", "cookie", "set-cookie", "x-api-key", "api-key"}

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config or {})
            session = requests.Session()
            session.headers.update(
                {
                    "Accept": str(normalized.get("accept") or "application/json"),
                    "User-Agent": str(normalized.get("user_agent") or "trim-connectors-acumatica/1.0"),
                }
            )
            session.verify = normalized["verify_tls"]
            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            self.config = normalized
            self.client = {
                "session": session,
                "profiles": self._validate_profiles(normalized.get("profiles")),
                "auth_mode": "session_cookie",
            }
            self.source(
                host=normalized["base_url"],
                source_type="erp",
                vendor="acumatica",
                extra={
                    "api": "rest+odata",
                    "tenant": normalized.get("company"),
                    "branch": normalized.get("branch"),
                },
            )
            if normalized["dry_run"]:
                self.connected = True
                return True
            self._login()
            self.connected = True
            return True
        except Exception as exc:
            log_event("error", "acumatica.connect_failed", connector=self.connector_id, error=str(exc), config=self._sanitize_for_log(config))
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        if isinstance(self.client, dict):
            session = self.client.get("session")
            if session is not None and self.connected and not self.config.get("dry_run"):
                try:
                    logout_url = self._build_url(self.config.get("logout_path") or "/entity/auth/logout")
                    session.post(logout_url, timeout=self.timeout_seconds)
                except Exception:
                    pass
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="acumatica")
        try:
            effective = self._normalize_query(self._resolve_nested_env_values(dict(query or {})))
            request_spec = self._build_request_spec(effective, allow_unconnected=bool(effective.get("dry_run", False)))
            if effective["dry_run"]:
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    [{
                        "mode": request_spec["mode"],
                        "method": request_spec["method"],
                        "url": request_spec["url"],
                        "result": "ok",
                    }],
                    {
                        "mode": "dry_run",
                        "request": self._preview_request(request_spec),
                        "profile": effective.get("profile"),
                    },
                    time.time() - start,
                )
            self._ensure_connected()
            response = self._request_once(request_spec)
            records, metadata = self._normalize_response(response, request_spec)
            metadata.update({
                "mode": request_spec["mode"],
                "request": self._preview_request(request_spec),
                "record_count": len(records),
            })
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event("error", "acumatica.read_failed", connector=self.connector_id, error=error_payload, query=self._sanitize_for_log(query), source=source)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="acumatica")
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "base_url": self.config.get("base_url"),
                        "company": self.config.get("company"),
                        "branch": self.config.get("branch"),
                    }],
                    {
                        "mode": "dry_run",
                        "auth_mode": "session_cookie",
                        "entity_path": self.config.get("entity_path"),
                        "odata_path": self.config.get("odata_path"),
                    },
                    time.time() - start,
                )
            self._ensure_connected()
            test_spec = self._build_request_spec({"mode": "entity_discovery", "path": self.config.get("entity_path") or "/entity", "method": "GET"})
            response = self._request_once(test_spec)
            records, metadata = self._normalize_response(response, test_spec)
            sample = records[0] if records else None
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "base_url": self.config.get("base_url"),
                    "company": self.config.get("company"),
                    "branch": self.config.get("branch"),
                    "status_code": metadata.get("status_code"),
                    "sample": sample,
                }],
                metadata,
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="erp", vendor="acumatica")
        items: List[dict] = []
        profiles = sorted(self._profiles().keys())
        if profiles:
            items.append({"type": "profiles", "source": source, "available_profiles": profiles})
        items.append({
            "type": "coverage",
            "source": source,
            "supported_today": [
                "Session-based login via /entity/auth/login",
                "Read-only contract-based REST entity reads",
                "Read-only OData reads when published by the tenant",
                "Endpoint discovery through /entity and /odata where exposed",
                "Profiles, dry_run and runtime-facing request traces",
            ],
            "out_of_scope": [
                "Mutation/write workflows by default",
                "Universal validation of tenant-specific custom fields or custom contracts without a real tenant",
            ],
        })
        notes = {
            "type": "notes",
            "source": source,
            "product": "Acumatica",
            "transport": "REST contract-based API + OData",
            "relation": [
                "This connector intentionally uses the Acumatica REST contract-based API and optional OData reads.",
                "Discovery quality depends on what the tenant publishes under /entity and /odata plus any installed custom endpoints.",
                "Final field/entity validation still depends on the real tenant, customization packages, contracts and permissions.",
            ],
        }
        items.append(notes)
        if self.config.get("dry_run"):
            items.append({
                "type": "endpoint_preview",
                "source": source,
                "items": [
                    {"mode": "entity", "path": "/entity/Default/22.200.001/Customer", "note": "Typical contract-based entity path"},
                    {"mode": "odata", "path": "/odata/Customer", "note": "Typical OData entity path when published"},
                ],
            })
            return items
        if not self.connected or not self.client:
            return items
        try:
            entity_spec = self._build_request_spec({"mode": "entity_discovery", "path": self.config.get("entity_path") or "/entity", "method": "GET"})
            entity_response = self._request_once(entity_spec)
            entity_records, entity_meta = self._normalize_response(entity_response, entity_spec)
            items.append({
                "type": "entity_endpoints",
                "source": source,
                "count_preview": len(entity_records),
                "preview": entity_records[:20],
                "metadata": entity_meta,
            })
            if self.config.get("discover_odata", True):
                odata_spec = self._build_request_spec({"mode": "odata_discovery", "path": self.config.get("odata_path") or "/odata", "method": "GET"})
                odata_response = self._request_once(odata_spec)
                odata_records, odata_meta = self._normalize_response(odata_response, odata_spec)
                items.append({
                    "type": "odata_endpoints",
                    "source": source,
                    "count_preview": len(odata_records),
                    "preview": odata_records[:20],
                    "metadata": odata_meta,
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)
        base_url = str(normalized.get("base_url") or normalized.get("host") or "").strip().rstrip("/")
        if not base_url:
            raise ConfigError("base_url or host is required")
        if not base_url.startswith(("https://", "http://")):
            raise ConfigError("base_url must start with http:// or https://")
        normalized["base_url"] = base_url
        normalized["username"] = self._required_string(normalized.get("username") or normalized.get("name") or normalized.get("user"), field="username")
        normalized["password"] = self._required_string(normalized.get("password"), field="password")
        normalized["company"] = self._optional_string(normalized.get("company") or normalized.get("tenant"))
        normalized["branch"] = self._optional_string(normalized.get("branch"))
        normalized["locale"] = self._optional_string(normalized.get("locale"))
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 5.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["entity_path"] = str(normalized.get("entity_path") or self.DEFAULT_ENTITY_PATH)
        normalized["odata_path"] = str(normalized.get("odata_path") or self.DEFAULT_ODATA_PATH)
        normalized["login_path"] = str(normalized.get("login_path") or "/entity/auth/login")
        normalized["logout_path"] = str(normalized.get("logout_path") or "/entity/auth/logout")
        normalized["discover_odata"] = self._coerce_bool(normalized.get("discover_odata", True), field="discover_odata")
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

    def _login(self) -> None:
        request_spec = {
            "mode": "login",
            "method": "POST",
            "url": self._build_url(self.config.get("login_path") or "/entity/auth/login"),
            "params": None,
            "headers": {"Content-Type": "application/json", "Accept": "application/json"},
            "json": {
                "name": self.config["username"],
                "password": self.config["password"],
            },
            "timeout": self.timeout_seconds,
            "response_mode": "json",
        }
        if self.config.get("company"):
            request_spec["json"]["company"] = self.config["company"]
        if self.config.get("branch"):
            request_spec["json"]["branch"] = self.config["branch"]
        if self.config.get("locale"):
            request_spec["json"]["locale"] = self.config["locale"]
        self._request_once(request_spec)

    def _normalize_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = self._apply_profile(query)
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        mode = str(effective.get("mode") or effective.get("operation") or "entity").strip().lower()
        aliases = {
            "contract": "entity",
            "contract_api": "entity",
            "entity_get": "entity",
            "odata_query": "odata",
            "endpoint_list": "entity_discovery",
        }
        mode = aliases.get(mode, mode)
        if mode not in {"entity", "odata", "entity_discovery", "odata_discovery", "raw"}:
            raise ConfigError("mode must be one of: entity, odata, entity_discovery, odata_discovery, raw")
        method = str(effective.get("method") or ("GET" if not effective.get("json") and not effective.get("body") else "POST")).upper()
        if method not in {"GET", "HEAD"} and not self._coerce_bool(effective.get("allow_mutation", False), field="allow_mutation"):
            raise ConfigError("read() blocks mutating or ambiguous HTTP methods by default; pass allow_mutation=true only if you explicitly want side effects")
        effective["mode"] = mode
        effective["method"] = method
        return effective

    def _build_request_spec(self, query: Dict[str, Any], *, allow_unconnected: bool = False) -> Dict[str, Any]:
        if not allow_unconnected:
            self._ensure_connected()
        mode = query["mode"]
        path = self._resolve_path(query)
        url = self._build_url(path)
        headers = {"Accept": str(query.get("accept") or "application/json")}
        headers.update(self._coerce_mapping(query.get("headers"), field="headers"))
        if query.get("json") is not None:
            headers.setdefault("Content-Type", "application/json")
        return {
            "mode": mode,
            "method": query["method"],
            "url": url,
            "params": self._coerce_mapping(query.get("params"), field="params"),
            "headers": headers,
            "json": self._coerce_json_body(query.get("json")),
            "data": query.get("body"),
            "timeout": self._coerce_float(query.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.001),
            "response_mode": str(query.get("response_mode", "json")).lower(),
            "record_path": query.get("record_path"),
            "include_response_headers": self._coerce_bool(query.get("include_response_headers", False), field="include_response_headers"),
            "query_trace": self._query_trace(query, path),
        }

    def _resolve_path(self, query: Dict[str, Any]) -> str:
        if query.get("path") not in (None, ""):
            return str(query["path"])
        mode = query["mode"]
        if mode == "entity":
            if query.get("endpoint_path") not in (None, ""):
                return str(query["endpoint_path"])
            endpoint = self._required_string(query.get("endpoint") or query.get("entity") or query.get("resource"), field="endpoint/entity")
            version = self._required_string(query.get("version") or query.get("endpoint_version"), field="version")
            root = str(self.config.get("entity_path") or "/entity").rstrip("/")
            path = f"{root}/{endpoint.strip('/')}/{version.strip('/')}"
            if query.get("record") not in (None, ""):
                path = f"{path}/{str(query['record']).strip('/')}"
            return path
        if mode == "odata":
            if query.get("entity_set") not in (None, ""):
                return f"{str(self.config.get('odata_path') or '/odata').rstrip('/')}/{str(query['entity_set']).strip('/')}"
            return str(query.get("odata_path") or self.config.get("odata_path") or "/odata")
        if mode == "entity_discovery":
            return str(query.get("path") or self.config.get("entity_path") or "/entity")
        if mode == "odata_discovery":
            return str(query.get("path") or self.config.get("odata_path") or "/odata")
        return self._required_string(query.get("raw_path") or query.get("path"), field="raw_path/path")

    def _request_once(self, request_spec: Dict[str, Any]) -> requests.Response:
        session: requests.Session = self.client["session"]
        url = self._append_query(request_spec["url"], request_spec.get("params") or {})
        data = request_spec.get("data")
        if request_spec.get("json") is not None:
            data = json.dumps(request_spec["json"])

        def _do_request():
            response = session.request(
                request_spec["method"],
                url,
                headers=request_spec.get("headers") or {},
                data=data,
                timeout=request_spec["timeout"],
            )
            self._raise_for_status(response, request_spec["method"], url)
            return response

        response, meta = self.with_retry(_do_request)
        log_event("info", "acumatica.request", connector=self.connector_id, method=request_spec["method"], url=url, attempts=meta["attempts"])
        return response

    def _normalize_response(self, response: requests.Response, request_spec: Dict[str, Any]) -> tuple[List[dict], Dict[str, Any]]:
        response_mode = request_spec.get("response_mode", "json")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        metadata: Dict[str, Any] = {
            "status_code": response.status_code,
            "url": response.url,
            "content_type": content_type or None,
            "query_trace": request_spec.get("query_trace"),
        }
        if request_spec.get("include_response_headers"):
            metadata["response_headers"] = dict(response.headers)
        if response_mode not in {"json", "text", "auto"}:
            raise ConfigError("response_mode must be one of: json, text, auto")
        if response_mode == "text":
            return ([{"type": "text", "content": response.text}], metadata)
        if response_mode == "auto" and not self._looks_like_json(content_type, response.text):
            return ([{"type": "text", "content": response.text}], metadata)
        try:
            payload = response.json()
        except Exception as exc:
            raise ReadError("Response was expected to be JSON but could not be parsed", details={"url": response.url, "content_type": content_type}) from exc
        records = self._extract_records(payload, request_spec.get("record_path"))
        metadata.update(self._extract_metadata(payload))
        return records, metadata

    def _extract_records(self, payload: Any, record_path: Optional[str]) -> List[dict]:
        current = payload
        if record_path:
            current = self._extract_path(payload, str(record_path))
        elif isinstance(payload, dict):
            if isinstance(payload.get("value"), list):
                current = payload["value"]
            elif isinstance(payload.get("entity"), list):
                current = payload["entity"]
            elif isinstance(payload.get("entities"), list):
                current = payload["entities"]
        if isinstance(current, list):
            return [item if isinstance(item, dict) else {"value": item} for item in current]
        if isinstance(current, dict):
            return [current]
        return [{"value": current}]

    def _extract_metadata(self, payload: Any) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {}
        if isinstance(payload, dict):
            for key in ("@odata.context", "@odata.count", "@odata.nextLink"):
                if key in payload:
                    metadata[key.replace("@odata.", "odata_")] = payload[key]
            for key in ("version", "name", "value"):
                if key in payload and not isinstance(payload[key], (dict, list)):
                    metadata[key] = payload[key]
        return metadata

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        profile_name = query.get("profile")
        if profile_name in (None, ""):
            return query
        profile = self._profiles().get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        for key, value in query.items():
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
        if profiles in (None, "", {}):
            return {}
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {"mode", "operation", "endpoint", "entity", "resource", "version", "record", "entity_set", "odata_path", "path", "raw_path", "params", "headers", "response_mode", "record_path", "allow_mutation", "method", "domain", "json", "body", "timeout_seconds", "include_response_headers", "accept"}
        validated: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            validated[str(name)] = dict(profile)
        return validated

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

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
            "response_preview": (response.text or "")[:1000],
        }
        if status in {401, 403}:
            raise AuthError(f"HTTP {status} authentication/authorization error", details=details)
        if status == 404:
            raise ReadError("HTTP 404 resource not found", details=details)
        if status == 429:
            raise RateLimitError("HTTP 429 rate limit exceeded", details=details)
        if status in {408, 425, 500, 502, 503, 504}:
            raise TransientConnectionError(f"HTTP {status} transient server error", details=details)
        if 400 <= status <= 499:
            raise PermanentConnectionError(f"HTTP {status} client error", details=details)
        raise ReadError(f"Unexpected HTTP status {status}", details=details)

    def _query_trace(self, query: Dict[str, Any], path: str) -> Dict[str, Any]:
        return {
            "mode": query.get("mode"),
            "method": query.get("method"),
            "path": path,
            "endpoint": query.get("endpoint") or query.get("entity") or query.get("resource"),
            "version": query.get("version"),
            "entity_set": query.get("entity_set"),
        }

    def _preview_request(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "mode": request_spec.get("mode"),
            "method": request_spec.get("method"),
            "url": self._append_query(request_spec["url"], request_spec.get("params") or {}),
            "headers": self._sanitize_headers(request_spec.get("headers") or {}),
            "query_trace": request_spec.get("query_trace"),
        }

    def _build_url(self, path: str) -> str:
        if str(path).startswith(("http://", "https://")):
            return str(path)
        return urljoin(f"{self.config['base_url'].rstrip('/')}/", str(path).lstrip("/"))

    def _append_query(self, url: str, params: Dict[str, Any]) -> str:
        parsed = urlparse(url)
        merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in (params or {}).items():
            if value is not None:
                merged[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))

    def _extract_path(self, payload: Any, path: str) -> Any:
        current = payload
        normalized = str(path).replace("[", ".").replace("]", "")
        for raw_part in normalized.split("."):
            part = raw_part.strip()
            if not part:
                continue
            if isinstance(current, list):
                current = current[int(part)]
                continue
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

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        return {
            "code": getattr(exc, "code", "exception"),
            "message": str(exc) or getattr(exc, "code", "exception"),
            "details": getattr(exc, "details", {}) if hasattr(exc, "details") else {},
        }

    def _sanitize_headers(self, headers: Dict[str, Any]) -> Dict[str, Any]:
        sanitized = {}
        for key, value in dict(headers or {}).items():
            lowered = str(key).lower()
            sanitized[str(key)] = "***" if lowered in self.REDACTED_KEYS or any(token in lowered for token in ("token", "secret", "password", "cookie", "auth")) else value
        return sanitized

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if str(key).lower() == "headers":
                    result[str(key)] = self._sanitize_headers(item)
                else:
                    result[str(key)] = self._sanitize_for_log(item, key_name=str(key))
            return result
        if isinstance(value, list):
            return [self._sanitize_for_log(item, key_name=key_name) for item in value]
        if any(token in lowered for token in ("token", "secret", "password", "cookie", "auth")):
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

    def _coerce_json_body(self, value: Any) -> Any:
        if value in (None, ""):
            return None
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value

    def _required_string(self, value: Any, *, field: str) -> str:
        text = self._optional_string(value)
        if not text:
            raise ConfigError(f"{field} is required")
        return text

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"1", "true", "yes", "on"}:
                return True
            if lowered in {"0", "false", "no", "off"}:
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

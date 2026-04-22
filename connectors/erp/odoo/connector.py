from __future__ import annotations

import socket
import ssl
import time
import xmlrpc.client
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import AuthError, ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event


class TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout: float):
        super().__init__()
        self.timeout = timeout

    def make_connection(self, host):  # pragma: no cover - exercised indirectly
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


class TimeoutSafeTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout: float, context: Optional[ssl.SSLContext] = None):
        super().__init__(context=context)
        self.timeout = timeout

    def make_connection(self, host):  # pragma: no cover - exercised indirectly
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection


class OdooConnector(BaseConnector):
    connector_id = "odoo"
    auth_type = "credentials"
    category = "erp"
    timeout_seconds = 20
    max_retries = 3
    MUTATING_METHODS = {
        "create",
        "write",
        "unlink",
        "copy",
        "load",
        "button_immediate_install",
        "button_immediate_upgrade",
        "button_immediate_uninstall",
    }

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            common_proxy = self._build_server_proxy(normalized["common_endpoint"], normalized)
            object_proxy = self._build_server_proxy(normalized["object_endpoint"], normalized)
            version_info = self._call_rpc(lambda: common_proxy.version(), operation="version")
            uid = self._call_rpc(
                lambda: common_proxy.authenticate(
                    normalized["database"],
                    normalized["username"],
                    normalized["password"],
                    dict(normalized.get("context") or {}),
                ),
                operation="authenticate",
            )
            if not isinstance(uid, int) or uid <= 0:
                raise AuthError("Odoo authentication failed", details={"uid": uid})

            self.timeout_seconds = normalized["timeout_seconds"]
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = normalized["max_retries"]
            self.retry_policy.base_delay_seconds = normalized["retry_base_delay_seconds"]
            self.retry_policy.backoff_multiplier = normalized["retry_backoff_multiplier"]
            self.retry_policy.max_delay_seconds = normalized["retry_max_delay_seconds"]
            self.config = normalized
            self.client = {
                "common": common_proxy,
                "object": object_proxy,
                "uid": uid,
                "version": version_info,
                "profiles": self._validate_profiles(normalized.get("profiles")),
            }
            source = self.source(
                host=normalized["base_url"],
                source_type="erp",
                vendor="odoo",
                extra={
                    "database": normalized["database"],
                    "api": "xmlrpc",
                    "uid": uid,
                },
            )
            log_event(
                "info",
                "odoo.connect.success",
                connector=self.connector_id,
                source=source,
                config=self._sanitize_for_log(normalized),
                version=self._summarize_version(version_info),
            )
            self.connected = True
            return True
        except Exception as exc:
            log_event(
                "error",
                "odoo.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="erp", vendor="odoo")
        try:
            effective = self._normalize_query(query)
            request_spec = self._build_request_spec(effective)
            if effective["dry_run"]:
                return self.ok(
                    source,
                    "raw",
                    [{
                        "mode": request_spec["mode"],
                        "model": request_spec.get("model"),
                        "method": request_spec["method"],
                        "result": "ok",
                    }],
                    {"mode": "dry_run", "request": self._public_request_spec(request_spec)},
                    time.time() - start,
                )

            self._ensure_connected()
            result = self._execute_request_spec(request_spec)
            records, metadata = self._normalize_result(result, request_spec)
            metadata.update({
                "mode": request_spec["mode"],
                "model": request_spec.get("model"),
                "method": request_spec["method"],
                "request": self._public_request_spec(request_spec),
            })
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event(
                "error",
                "odoo.read.failed",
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
        source = self._last_source or self.source(source_type="erp", vendor="odoo")
        try:
            self._ensure_connected()
            if self._coerce_bool(self.config.get("dry_run", False), field="dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "api": "xmlrpc",
                        "database": self.config.get("database"),
                    }],
                    {"mode": "dry_run"},
                    time.time() - start,
                )

            version_info = self._call_rpc(lambda: self.client["common"].version(), operation="version")
            healthcheck_model = str(self.config.get("healthcheck_model", "res.partner"))
            access_ok = self._execute_kw(
                healthcheck_model,
                "check_access_rights",
                ["read"],
                {"raise_exception": False},
            )
            record = {
                "test": "connected",
                "api": "xmlrpc",
                "database": self.config.get("database"),
                "uid": self.client.get("uid"),
                "server_version": version_info.get("server_version") if isinstance(version_info, dict) else None,
                "protocol_version": version_info.get("protocol_version") if isinstance(version_info, dict) else None,
                "healthcheck_model": healthcheck_model,
                "read_access": bool(access_ok),
            }
            return self.ok(source, "raw", [record], {"version": self._summarize_version(version_info)}, time.time() - start)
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
        source = self._last_source or self.source(source_type="erp", vendor="odoo")
        items: List[dict] = []
        try:
            profiles = sorted(self._profiles().keys())
            if profiles:
                items.append({
                    "type": "profiles",
                    "available_profiles": profiles,
                    "source": source,
                })
            if not self.connected or not self.client:
                return items or [{"hint": "Connect first to inspect Odoo models via XML-RPC."}]

            version = self.client.get("version") or self._call_rpc(lambda: self.client["common"].version(), operation="version")
            items.append({
                "type": "server",
                "source": source,
                "database": self.config.get("database"),
                "api": "xmlrpc",
                "version": self._summarize_version(version),
            })
            model_limit = self._coerce_int(self.config.get("discover_limit", 25), field="discover_limit", minimum=1)
            model_rows = self._execute_kw(
                "ir.model",
                "search_read",
                [[[]]],
                {"fields": ["model", "name", "state", "transient"], "limit": model_limit, "order": "model asc"},
            )
            items.append({
                "type": "models",
                "source": source,
                "count_preview": len(model_rows) if isinstance(model_rows, list) else 0,
                "preview": model_rows if isinstance(model_rows, list) else [{"value": model_rows}],
            })
            discover_models = self.config.get("discover_models") or []
            for model_name in discover_models:
                field_meta = self._execute_kw(
                    str(model_name),
                    "fields_get",
                    [],
                    {"attributes": ["string", "help", "type", "required", "readonly"]},
                )
                preview = []
                if isinstance(field_meta, dict):
                    for key in sorted(field_meta.keys())[: min(50, model_limit * 2)]:
                        preview.append({"field": key, **(field_meta[key] if isinstance(field_meta[key], dict) else {"value": field_meta[key]})})
                items.append({
                    "type": "model_fields",
                    "source": source,
                    "model": str(model_name),
                    "count_preview": len(preview),
                    "preview": preview,
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        normalized = dict(resolved)
        normalized["base_url"] = self._build_base_url(normalized)
        normalized["database"] = self._required_string(
            normalized.get("database") or normalized.get("db"), field="database"
        )
        normalized["username"] = self._required_string(
            normalized.get("username") or normalized.get("login") or normalized.get("user"), field="username"
        )
        normalized["password"] = self._required_string(
            normalized.get("api_key") or normalized.get("password") or normalized.get("token"), field="password"
        )
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls")
        normalized["allow_none"] = self._coerce_bool(normalized.get("allow_none", False), field="allow_none")
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(
            normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 5.0)),
            field="retry_total_time_budget_seconds",
            minimum=0.0,
        )
        normalized["retry_base_delay_seconds"] = self._coerce_float(
            normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds),
            field="retry_base_delay_seconds",
            minimum=0.0,
        )
        normalized["retry_backoff_multiplier"] = self._coerce_float(
            normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier),
            field="retry_backoff_multiplier",
            minimum=1.0,
        )
        normalized["retry_max_delay_seconds"] = self._coerce_float(
            normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds),
            field="retry_max_delay_seconds",
            minimum=0.0,
        )
        normalized["context"] = self._coerce_mapping(normalized.get("context"), field="context")
        normalized["discover_models"] = self._coerce_string_list(normalized.get("discover_models"), field="discover_models")
        normalized["discover_limit"] = self._coerce_int(normalized.get("discover_limit", 25), field="discover_limit", minimum=1)
        normalized["common_endpoint"] = urljoin(normalized["base_url"].rstrip("/") + "/", "xmlrpc/2/common")
        normalized["object_endpoint"] = urljoin(normalized["base_url"].rstrip("/") + "/", "xmlrpc/2/object")
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = self._resolve_nested_env_values(dict(query or {}))
        effective = self._apply_profile(effective)
        effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
        mode = str(effective.get("mode") or effective.get("operation") or "search_read").lower()
        aliases = {"list": "search_read", "count": "search_count", "schema": "fields_get", "execute": "execute_kw"}
        effective["mode"] = aliases.get(mode, mode)
        allowed = {"search_read", "search", "search_count", "read", "fields_get", "execute_kw"}
        if effective["mode"] not in allowed:
            raise ConfigError("mode must be one of search_read, search, search_count, read, fields_get, execute_kw")
        model = effective.get("model") or effective.get("resource") or effective.get("entity")
        if effective["mode"] != "execute_kw" and model in (None, ""):
            raise ConfigError("model is required")
        if effective["mode"] == "execute_kw":
            if effective.get("model") in (None, ""):
                raise ConfigError("model is required for execute_kw")
            if effective.get("method") in (None, ""):
                raise ConfigError("method is required for execute_kw")
        if effective.get("fields") not in (None, "") and not isinstance(effective.get("fields"), list):
            raise ConfigError("fields must be a list")
        if effective.get("ids") not in (None, "") and not isinstance(effective.get("ids"), list):
            raise ConfigError("ids must be a list")
        return effective

    def _build_request_spec(self, query: Dict[str, Any]) -> Dict[str, Any]:
        mode = query["mode"]
        if mode == "search_read":
            kwargs = self._collect_common_kwargs(query)
            return {
                "mode": mode,
                "model": str(query["model"]),
                "method": "search_read",
                "args": [self._normalize_domain(query.get("domain", []))],
                "kwargs": kwargs,
            }
        if mode == "search":
            kwargs = self._collect_common_kwargs(query, include_fields=False)
            return {
                "mode": mode,
                "model": str(query["model"]),
                "method": "search",
                "args": [self._normalize_domain(query.get("domain", []))],
                "kwargs": kwargs,
            }
        if mode == "search_count":
            return {
                "mode": mode,
                "model": str(query["model"]),
                "method": "search_count",
                "args": [self._normalize_domain(query.get("domain", []))],
                "kwargs": {},
            }
        if mode == "read":
            ids = query.get("ids")
            if ids in (None, ""):
                if query.get("id") in (None, ""):
                    raise ConfigError("ids or id is required for mode=read")
                ids = [query.get("id")]
            kwargs = {}
            if query.get("fields") not in (None, ""):
                kwargs["fields"] = list(query["fields"])
            return {
                "mode": mode,
                "model": str(query["model"]),
                "method": "read",
                "args": [list(ids)],
                "kwargs": kwargs,
            }
        if mode == "fields_get":
            kwargs = {}
            attributes = query.get("attributes")
            if attributes not in (None, ""):
                if not isinstance(attributes, list):
                    raise ConfigError("attributes must be a list")
                kwargs["attributes"] = attributes
            field_names = query.get("field_names") or query.get("fields") or []
            if field_names not in (None, "") and not isinstance(field_names, list):
                raise ConfigError("field_names/fields must be a list")
            return {
                "mode": mode,
                "model": str(query["model"]),
                "method": "fields_get",
                "args": [field_names] if field_names else [],
                "kwargs": kwargs,
            }
        method = str(query.get("method"))
        if not self._coerce_bool(query.get("allow_mutation", False), field="allow_mutation") and method in self.MUTATING_METHODS:
            raise ConfigError(f"method {method} is blocked in read(); pass allow_mutation=true only if you explicitly want side effects")
        args = query.get("args", [])
        kwargs = self._coerce_mapping(query.get("kwargs"), field="kwargs")
        if not isinstance(args, list):
            raise ConfigError("args must be a list")
        return {
            "mode": mode,
            "model": str(query["model"]),
            "method": method,
            "args": args,
            "kwargs": kwargs,
        }

    def _execute_request_spec(self, request_spec: Dict[str, Any]) -> Any:
        return self._execute_kw(request_spec["model"], request_spec["method"], request_spec["args"], request_spec.get("kwargs") or {})

    def _execute_kw(self, model: str, method: str, args: List[Any], kwargs: Dict[str, Any]) -> Any:
        return self._call_rpc(
            lambda: self.client["object"].execute_kw(
                self.config["database"],
                self.client["uid"],
                self.config["password"],
                str(model),
                str(method),
                list(args),
                dict(kwargs or {}),
            ),
            operation=f"execute_kw:{model}.{method}",
        )

    def _call_rpc(self, fn, *, operation: str) -> Any:
        def _wrapped():
            try:
                return fn()
            except xmlrpc.client.Fault as exc:
                raise self._map_fault(exc, operation=operation) from exc
            except (socket.timeout, TimeoutError) as exc:
                raise TransientConnectionError(f"Odoo RPC timeout during {operation}", details={"operation": operation}) from exc
            except ssl.SSLError as exc:
                raise PermanentConnectionError(f"Odoo TLS/SSL error during {operation}", details={"operation": operation}) from exc
            except OSError as exc:
                raise TransientConnectionError(f"Odoo network error during {operation}", details={"operation": operation, "error": str(exc)}) from exc
            except xmlrpc.client.ProtocolError as exc:
                raise self._map_protocol_error(exc, operation=operation) from exc
        result, _meta = self.with_retry(_wrapped)
        return result

    def _map_fault(self, fault: xmlrpc.client.Fault, *, operation: str) -> Exception:
        text = f"{fault.faultString or ''}".strip()
        lowered = text.lower()
        details = {"fault_code": fault.faultCode, "fault_string": text, "operation": operation}
        if any(token in lowered for token in ("accessdenied", "access denied", "authentication", "login", "password", "api key", "credential")):
            return AuthError(f"Odoo authentication error during {operation}", details=details)
        if any(token in lowered for token in ("accesserror", "permission", "not allowed", "forbidden")):
            return AuthError(f"Odoo authorization error during {operation}", details=details)
        if any(token in lowered for token in ("missingerror", "valueerror", "validationerror", "usererror", "warning")):
            return ReadError(f"Odoo rejected RPC call during {operation}", details=details)
        return PermanentConnectionError(f"Odoo RPC fault during {operation}", details=details)

    def _map_protocol_error(self, exc: xmlrpc.client.ProtocolError, *, operation: str) -> Exception:
        details = {
            "operation": operation,
            "url": getattr(exc, "url", None),
            "status_code": getattr(exc, "errcode", None),
            "reason": getattr(exc, "errmsg", None),
            "headers": dict(getattr(exc, "headers", {}) or {}),
        }
        status = getattr(exc, "errcode", None)
        if status in {401, 403}:
            return AuthError(f"Odoo HTTP authentication error during {operation}", details=details)
        if status in {408, 425, 429, 500, 502, 503, 504}:
            return TransientConnectionError(f"Odoo transient HTTP error during {operation}", details=details)
        if status == 404:
            return PermanentConnectionError(f"Odoo XML-RPC endpoint not found during {operation}", details=details)
        return PermanentConnectionError(f"Odoo HTTP protocol error during {operation}", details=details)

    def _normalize_result(self, result: Any, request_spec: Dict[str, Any]) -> tuple[list, dict]:
        metadata: Dict[str, Any] = {}
        method = request_spec["method"]
        if method == "search_count":
            metadata["count"] = int(result or 0)
            return [{"count": int(result or 0)}], metadata
        if isinstance(result, list):
            if method == "search" and all(not isinstance(item, dict) for item in result):
                records = [{"id": item} for item in result]
            else:
                records = [item if isinstance(item, dict) else {"value": item} for item in result]
            metadata["record_count"] = len(records)
            return records, metadata
        if isinstance(result, dict):
            if method == "fields_get":
                preview = []
                for field_name in sorted(result.keys()):
                    field_value = result[field_name]
                    preview.append({"field": field_name, **(field_value if isinstance(field_value, dict) else {"value": field_value})})
                metadata["field_count"] = len(preview)
                return preview, metadata
            metadata["record_count"] = 1
            return [result], metadata
        if isinstance(result, bool):
            return [{"result": result}], metadata
        return [{"value": result}], metadata

    def _build_server_proxy(self, url: str, config: Dict[str, Any]):
        timeout = float(config["timeout_seconds"])
        if url.startswith("https://"):
            context = ssl.create_default_context()
            if not config.get("verify_tls", True):
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            transport = TimeoutSafeTransport(timeout=timeout, context=context)
        else:
            transport = TimeoutTransport(timeout=timeout)
        return xmlrpc.client.ServerProxy(url, allow_none=bool(config.get("allow_none", False)), transport=transport)

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise ConfigError("Connector is not connected")

    def _build_base_url(self, config: Dict[str, Any]) -> str:
        base_url = self._optional_string(config.get("base_url") or config.get("host"))
        if not base_url:
            raise ConfigError("base_url or host is required")
        if not base_url.startswith(("http://", "https://")):
            raise ConfigError("base_url must start with http:// or https://")
        return base_url.rstrip("/")

    def _profiles(self) -> Dict[str, Dict[str, Any]]:
        if isinstance(self.client, dict):
            return self.client.get("profiles", {})
        return self._validate_profiles(self.config.get("profiles")) if self.config else {}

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
            merged[key] = value
        merged["profile"] = str(profile_name)
        return merged

    def _validate_profiles(self, profiles: Any) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, ""):
            return {}
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {"mode", "model", "resource", "entity", "domain", "fields", "ids", "id", "limit", "offset", "order", "attributes", "field_names", "args", "kwargs", "method", "allow_mutation", "context"}
        validated: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            validated[str(name)] = dict(profile)
        return validated

    def _normalize_domain(self, value: Any) -> list:
        if value in (None, ""):
            return []
        if not isinstance(value, list):
            raise ConfigError("domain must be a list")
        return value

    def _collect_common_kwargs(self, query: Dict[str, Any], *, include_fields: bool = True) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {}
        if include_fields and query.get("fields") not in (None, ""):
            kwargs["fields"] = list(query["fields"])
        if query.get("limit") not in (None, ""):
            kwargs["limit"] = self._coerce_int(query["limit"], field="limit", minimum=0)
        if query.get("offset") not in (None, ""):
            kwargs["offset"] = self._coerce_int(query["offset"], field="offset", minimum=0)
        if query.get("order") not in (None, ""):
            kwargs["order"] = str(query["order"])
        if query.get("context") not in (None, ""):
            kwargs["context"] = self._coerce_mapping(query["context"], field="context")
        return kwargs

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, AuthError):
            return {"code": "auth_error", "message": str(exc), "details": getattr(exc, "details", {})}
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

    def _resolve_nested_env_values(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_nested_env_values(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_nested_env_values(v) for v in value]
        return AuthManager.resolve_env(value)

    def _public_request_spec(self, request_spec: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "mode": request_spec.get("mode"),
            "model": request_spec.get("model"),
            "method": request_spec.get("method"),
            "args": self._sanitize_for_log(request_spec.get("args"), key_name="args"),
            "kwargs": self._sanitize_for_log(request_spec.get("kwargs"), key_name="kwargs"),
        }

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            return {str(k): self._sanitize_for_log(v, key_name=str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(item, key_name=key_name) for item in value]
        if any(marker in lowered for marker in ("password", "token", "secret", "api_key")):
            return "***" if value not in (None, "") else value
        return value

    def _summarize_version(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {"value": payload}
        return {
            "server_version": payload.get("server_version"),
            "server_serie": payload.get("server_serie"),
            "protocol_version": payload.get("protocol_version"),
        }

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

    def _coerce_mapping(self, value: Any, *, field: str) -> Dict[str, Any]:
        if value in (None, ""):
            return {}
        if isinstance(value, dict):
            return dict(value)
        raise ConfigError(f"{field} must be a mapping")

    def _coerce_string_list(self, value: Any, *, field: str) -> List[str]:
        if value in (None, ""):
            return []
        if not isinstance(value, list):
            raise ConfigError(f"{field} must be a list")
        return [str(item) for item in value]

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

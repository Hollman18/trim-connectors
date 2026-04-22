from __future__ import annotations

import importlib
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import requests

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


class Dynamics365CRMConnector(BaseConnector):
    connector_id = "microsoft_dynamics_365_crm"
    auth_type = "oauth2"
    category = "crm"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_TOP = 100
    MAX_TOP = 5000
    DEFAULT_MAX_PAGES = 10

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._last_connect_error: Optional[Dict[str, Any]] = None

    def _coerce_int(
        self,
        value: Any,
        *,
        field: str,
        default: Optional[int] = None,
        minimum: Optional[int] = None,
        maximum: Optional[int] = None,
    ) -> int:
        if value in (None, ""):
            if default is None:
                raise ConfigError(f"{field} is required")
            value = default
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and parsed > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return parsed

    def _coerce_bool(self, value: Any, *, field: str, default: Optional[bool] = None) -> bool:
        if value in (None, ""):
            if default is None:
                raise ConfigError(f"{field} is required")
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            if value in (0, 1):
                return bool(value)
            raise ConfigError(f"{field} must be a boolean")
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"true", "1", "yes", "y", "on"}:
                return True
            if normalized in {"false", "0", "no", "n", "off"}:
                return False
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, tuple):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        raise ConfigError("Expected list-compatible value")

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = self.resolve_config(config)
        normalized = dict(resolved)

        resource_url = (
            normalized.get("resource_url")
            or normalized.get("environment_url")
            or normalized.get("base_url")
            or normalized.get("organization_url")
            or ""
        )
        normalized["resource_url"] = str(resource_url).strip().rstrip("/")
        self.require(normalized, ["resource_url"])
        if not normalized["resource_url"].startswith(("https://", "http://")):
            raise ConfigError("resource_url must start with https:// or http://")

        if not normalized.get("access_token"):
            self.require(normalized, ["tenant_id", "client_id", "client_secret"])

        api_version = str(normalized.get("api_version") or "v9.2").strip()
        if not api_version.startswith("v"):
            raise ConfigError("api_version must look like v9.2")
        normalized["api_version"] = api_version
        normalized["service_root_path"] = f"/api/data/{api_version}"
        normalized["whoami_path"] = str(normalized.get("whoami_path") or f"/api/data/{api_version}/WhoAmI").strip()
        normalized["entity_definitions_path"] = str(
            normalized.get("entity_definitions_path") or f"/api/data/{api_version}/EntityDefinitions"
        ).strip()
        normalized["authority_host"] = str(normalized.get("authority_host") or "https://login.microsoftonline.com").strip().rstrip("/")
        normalized["scope"] = str(normalized.get("scope") or f"{normalized['resource_url']}/.default").strip()
        normalized["timeout_seconds"] = self._coerce_int(
            normalized.get("timeout_seconds"),
            field="timeout_seconds",
            default=self.timeout_seconds,
            minimum=1,
            maximum=300,
        )
        normalized["max_retries"] = self._coerce_int(
            normalized.get("max_retries"),
            field="max_retries",
            default=self.max_retries,
            minimum=0,
            maximum=10,
        )
        normalized["top"] = self._coerce_int(
            normalized.get("top"),
            field="top",
            default=self.DEFAULT_TOP,
            minimum=1,
            maximum=self.MAX_TOP,
        )
        normalized["max_pages"] = self._coerce_int(
            normalized.get("max_pages"),
            field="max_pages",
            default=self.DEFAULT_MAX_PAGES,
            minimum=1,
            maximum=100,
        )
        normalized["verify_tls"] = self._coerce_bool(
            normalized.get("verify_tls", True),
            field="verify_tls",
            default=True,
        )
        normalized["include_formatted_values"] = self._coerce_bool(
            normalized.get("include_formatted_values", False),
            field="include_formatted_values",
            default=False,
        )
        normalized["include_annotations"] = str(normalized.get("include_annotations") or "").strip()
        normalized["user_agent"] = str(normalized.get("user_agent") or "trim-d365-crm-connector/1.0")
        normalized["discover_entities"] = self._coerce_list(normalized.get("discover_entities"))
        normalized["label_languages"] = self._coerce_list(normalized.get("label_languages"))
        normalized["connect_preflight"] = self._coerce_bool(normalized.get("connect_preflight", False), field="connect_preflight", default=False)
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profile = (self.config.get("profiles") or {}).get(str(profile_name))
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

    def _validate_profiles(self, profiles: Any) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, ""):
            return {}
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed = {
            "url", "endpoint", "path", "entity", "table", "entity_set", "key", "params", "select", "filter", "orderby",
            "expand", "count", "search", "top", "skip", "page_size", "record_path", "label_languages", "max_pages", "dry_run"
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

    def _sanitize(self, payload: Any) -> Any:
        sensitive = {"client_secret", "access_token", "authorization"}
        if isinstance(payload, dict):
            return {key: ("***" if key in sensitive and value else self._sanitize(value)) for key, value in payload.items()}
        if isinstance(payload, list):
            return [self._sanitize(item) for item in payload]
        return payload

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, RateLimitError, PermanentConnectionError, TransientConnectionError)):
            return exc
        message = str(exc).lower()
        if any(marker in message for marker in ["401", "403", "unauthorized", "forbidden", "aadsts", "invalid_client"]):
            return AuthError(str(exc))
        if any(marker in message for marker in ["429", "too many requests", "rate limit", "throttl"]):
            return RateLimitError(str(exc))
        if any(marker in message for marker in ["timeout", "timed out", "temporarily unavailable", "503", "502", "504", "connection reset"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _build_session(self, access_token: str, config: Dict[str, Any]) -> requests.Session:
        session = requests.Session()
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "OData-Version": "4.0",
            "OData-MaxVersion": "4.0",
            "If-None-Match": "null",
            "User-Agent": config["user_agent"],
        }
        include_annotations = config.get("include_annotations") or ""
        if config.get("include_formatted_values") and not include_annotations:
            include_annotations = 'OData.Community.Display.V1.FormattedValue'
        if include_annotations:
            headers["Prefer"] = f'odata.include-annotations="{include_annotations}"'
        session.headers.update(headers)
        session.verify = config["verify_tls"]
        return session

    def _authority(self, config: Dict[str, Any]) -> str:
        return f"{config['authority_host']}/{config['tenant_id']}"

    def _url(self, path: str) -> str:
        base = self.config["resource_url"].rstrip("/") + "/"
        clean = path[1:] if path.startswith("/") else path
        return urljoin(base, clean)

    def _append_query(self, url: str, params: Dict[str, Any]) -> str:
        parsed = urlparse(url)
        merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key, value in params.items():
            if value is not None:
                merged[str(key)] = str(value)
        return urlunparse(parsed._replace(query=urlencode(merged, doseq=True)))

    def _build_read_url(self, query: Dict[str, Any]) -> str:
        if query.get("url"):
            return str(query["url"])
        if query.get("endpoint"):
            endpoint = str(query["endpoint"])
            if endpoint.startswith(("http://", "https://")):
                return endpoint
            return self._url(endpoint)
        if query.get("path"):
            return self._url(str(query["path"]))

        entity = str(query.get("entity") or query.get("table") or query.get("entity_set") or "accounts").strip()
        key = query.get("key")
        path = f"{self.config['service_root_path']}/{entity}"
        if key not in (None, ""):
            path = f"{path}({key})"
        return self._url(path)

    def _build_read_params(self, query: Dict[str, Any]) -> Dict[str, Any]:
        params = dict(query.get("params") or {})
        select = query.get("select")
        if isinstance(select, list):
            select = ",".join(str(item) for item in select)
        if select:
            params["$select"] = select

        for source_key, odata_key in {
            "filter": "$filter",
            "orderby": "$orderby",
            "expand": "$expand",
            "count": "$count",
            "search": "$search",
        }.items():
            value = query.get(source_key)
            if value not in (None, ""):
                params[odata_key] = value

        if query.get("top") not in (None, ""):
            params["$top"] = self._coerce_int(query.get("top"), field="top", minimum=1, maximum=self.MAX_TOP)
        elif "$top" not in params and query.get("key") in (None, ""):
            params["$top"] = self.config.get("top", self.DEFAULT_TOP)

        if query.get("skip") not in (None, ""):
            params["$skip"] = self._coerce_int(query.get("skip"), field="skip", minimum=0)

        label_languages = query.get("label_languages") or self.config.get("label_languages")
        labels = self._coerce_list(label_languages)
        if labels:
            params["LabelLanguages"] = ",".join(labels)
        return params

    def _raise_for_response(self, response: Any, *, operation: str) -> None:
        status = int(getattr(response, "status_code", 0))
        if 200 <= status < 300:
            return
        text = getattr(response, "text", "") or ""
        headers = getattr(response, "headers", {}) or {}
        details = {
            "status_code": status,
            "reason": getattr(response, "reason", ""),
            "url": getattr(response, "url", ""),
        }
        if hasattr(headers, "get"):
            retry_after = headers.get("Retry-After")
            if retry_after:
                details["retry_after"] = retry_after

        if status in {401, 403}:
            raise AuthError(f"{operation} failed with HTTP {status}", details=details)
        if status == 404:
            raise PermanentConnectionError(f"{operation} failed with HTTP 404", details=details)
        if status == 429:
            raise RateLimitError(f"{operation} failed with HTTP 429", details=details)
        if status >= 500:
            raise TransientConnectionError(f"{operation} failed with HTTP {status}", details=details)
        raise PermanentConnectionError(f"{operation} failed with HTTP {status}: {text[:300]}", details=details)

    def _extract_records(self, payload: Any, record_path: Optional[str] = None) -> List[dict]:
        if record_path and isinstance(payload, dict):
            payload = self._extract_path(payload, record_path)
        elif isinstance(payload, dict) and "value" in payload:
            payload = payload.get("value")

        if payload is None:
            return []
        if isinstance(payload, list):
            return [item if isinstance(item, dict) else {"value": item} for item in payload]
        if isinstance(payload, dict):
            return [payload]
        return [{"value": payload}]

    def _extract_path(self, payload: Any, path: str) -> Any:
        current = payload
        normalized = path.replace("]", "").replace("[", ".")
        for part in [segment for segment in normalized.split(".") if segment]:
            if isinstance(current, list):
                current = current[int(part)]
            else:
                current = current[part]
        return current

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        operation: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        if not self.connected or not self.client:
            raise PermanentConnectionError("Connector is not connected")

        response, retry_meta = self.with_retry(
            lambda: self.client["session"].request(
                method=method,
                url=url,
                params=params,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        )
        self._raise_for_response(response, operation=operation)
        try:
            payload = response.json()
        except Exception as exc:
            raise PermanentConnectionError(f"{operation} returned a non-JSON response", details={"url": url}) from exc
        log_event(
            "info",
            f"d365crm.{operation}.success",
            connector=self.connector_id,
            url=url,
            params=params or {},
            retry=retry_meta,
        )
        return payload

    def _paginate(
        self,
        url: str,
        params: Dict[str, Any],
        *,
        record_path: Optional[str],
        max_pages: int,
        page_size: Optional[int] = None,
    ) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        visited_urls: List[str] = []
        pages = 0
        current_url = url
        current_params: Optional[Dict[str, Any]] = params
        current_headers: Optional[Dict[str, str]] = None
        if page_size:
            current_headers = {"Prefer": f"odata.maxpagesize={page_size}"}

        while current_url and pages < max_pages:
            pages += 1
            visited_urls.append(current_url)
            payload = self._request_json("GET", current_url, operation="read", params=current_params, headers=current_headers)
            records.extend(self._extract_records(payload, record_path=record_path))
            next_link = payload.get("@odata.nextLink") if isinstance(payload, dict) else None
            current_url = next_link
            current_params = None
            current_headers = None
            if not next_link:
                break

        metadata = {
            "pages_fetched": pages,
            "next_link_present": bool(current_url),
            "visited_urls": visited_urls,
            "row_count": len(records),
        }
        return records, metadata

    def connect(self, config: dict) -> bool:
        self.connected = False
        self.client = None
        self.config = {}
        self._last_connect_error = None
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = normalized["timeout_seconds"]
            self.max_retries = normalized["max_retries"]
            self.retry_policy.max_retries = self.max_retries
            self.retry_policy.total_time_budget_seconds = max(float(self.timeout_seconds), 1.0)
            self.source(host=normalized["resource_url"], source_type="crm", vendor="microsoft")

            if normalized.get("dry_run", False):
                self.client = {
                    "access_token": "dry-run",
                    "token_type": "Bearer",
                    "session": self._build_session("dry-run", normalized),
                }
                self.config = normalized
                self.connected = True
                return True

            access_token = str(normalized.get("access_token") or "").strip()
            retry_meta = {"attempts": 0}
            if not access_token:
                msal = importlib.import_module("msal")
                app = msal.ConfidentialClientApplication(
                    normalized["client_id"],
                    authority=self._authority(normalized),
                    client_credential=normalized["client_secret"],
                )
                token_result, retry_meta = self.with_retry(lambda: app.acquire_token_for_client(scopes=[normalized["scope"]]))
                access_token = str(token_result.get("access_token") or "")
                if not access_token:
                    error_message = token_result.get("error_description") or token_result.get("error") or "Failed to obtain access token"
                    raise AuthError(error_message, details={"token_result": self._sanitize(token_result), "retry": retry_meta})
                token_type = token_result.get("token_type", "Bearer")
            else:
                token_type = str(normalized.get("token_type") or "Bearer")

            self.client = {
                "access_token": access_token,
                "token_type": token_type,
                "session": self._build_session(access_token, normalized),
            }
            self.config = normalized
            self.connected = True
            if not normalized.get("dry_run", False) and normalized.get("connect_preflight", False):
                self._preflight_connection()
            log_event(
                "info",
                "d365crm.connect.success",
                connector=self.connector_id,
                resource_url=normalized["resource_url"],
                scope=normalized["scope"],
                retry=retry_meta,
            )
            return True
        except Exception as exc:
            classified = self._classify_exception(exc)
            self._last_connect_error = {"code": getattr(classified, "code", "connection_error"), "message": str(classified), "details": getattr(classified, "details", {})}
            log_event(
                "error",
                "d365crm.connect.failed",
                connector=self.connector_id,
                error=self._last_connect_error,
                config=self._sanitize(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        client = self.client if isinstance(self.client, dict) else None
        session = client.get("session") if client else None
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
        source = self._last_source or self.source(source_type="crm", vendor="microsoft")
        try:
            effective_query = self._apply_profile(dict(query or {}))
            if not effective_query.get("dry_run", False) and (not self.connected or not self.client):
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            url = self._build_read_url(effective_query)
            params = self._build_read_params(effective_query)
            record_path = effective_query.get("record_path")
            page_size = None
            if effective_query.get("page_size") not in (None, ""):
                page_size = self._coerce_int(effective_query.get("page_size"), field="page_size", minimum=1, maximum=self.MAX_TOP)

            if effective_query.get("dry_run", False):
                preview_headers = {}
                if page_size:
                    preview_headers["Prefer"] = f"odata.maxpagesize={page_size}"
                return self.ok(
                    source,
                    "raw",
                    [{"url": self._append_query(url, params), "method": "GET", "mode": "dry_run"}],
                    {
                        "request": {
                            "url": self._append_query(url, params),
                            "params": params,
                            "headers": preview_headers,
                        }
                    },
                    time.time() - start,
                )

            max_pages = self._coerce_int(
                effective_query.get("max_pages"),
                field="max_pages",
                default=self.config.get("max_pages", self.DEFAULT_MAX_PAGES),
                minimum=1,
                maximum=100,
            )
            records, metadata = self._paginate(url, params, record_path=record_path, max_pages=max_pages, page_size=page_size)
            metadata.update(
                {
                    "entity": effective_query.get("entity") or effective_query.get("table") or effective_query.get("entity_set"),
                    "request_url": self._append_query(url, params),
                    "record_path": record_path,
                    "query_options": sorted(params.keys()),
                    "page_size": page_size,
                }
            )
            if effective_query.get("profile"):
                metadata["profile"] = effective_query["profile"]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            classified = self._classify_exception(exc)
            return self.fail(
                source,
                str(classified),
                time.time() - start,
                code=getattr(classified, "code", "read_error"),
                details=getattr(classified, "details", {}),
            )

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="crm", vendor="microsoft")
        try:
            if not self.connected or not self.client:
                if self._last_connect_error:
                    return self.fail(source, self._last_connect_error["message"], time.time() - start, code=self._last_connect_error["code"], details=self._last_connect_error["details"])
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")
            if self.config.get("dry_run", False):
                return self.ok(source, "raw", [{"test": "configured", "mode": "dry_run"}], {}, time.time() - start)

            url = self._url(self.config.get("whoami_path", "/api/data/v9.2/WhoAmI"))
            payload = self._request_json("GET", url, operation="test")
            return self.ok(
                source,
                "raw",
                [
                    {
                        "test": "connected",
                        "path": self.config.get("whoami_path", "/api/data/v9.2/WhoAmI"),
                        "organization_id": payload.get("OrganizationId"),
                        "business_unit_id": payload.get("BusinessUnitId"),
                        "user_id": payload.get("UserId"),
                    }
                ],
                {},
                time.time() - start,
            )
        except Exception as exc:
            classified = self._classify_exception(exc)
            return self.fail(
                source,
                str(classified),
                time.time() - start,
                code=getattr(classified, "code", "connection_error"),
                details=getattr(classified, "details", {}),
            )

    def _entity_definitions_url(self) -> str:
        return self._url(self.config.get("entity_definitions_path", "/api/data/v9.2/EntityDefinitions"))

    def _attributes_url(self, logical_name: str) -> str:
        return self._url(
            f"{self.config.get('entity_definitions_path', '/api/data/v9.2/EntityDefinitions')}(LogicalName='{logical_name}')/Attributes"
        )

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="crm", vendor="microsoft")
        items: List[dict] = []
        profiles = sorted((self.config.get("profiles") or {}).keys())
        if profiles:
            items.append({"type": "profiles", "source": source, "available_profiles": profiles})
        if not self.connected or not self.client:
            return items or [
                {
                    "type": "hint",
                    "source": source,
                    "message": "Connect first to inspect Dataverse service metadata and EntityDefinitions.",
                }
            ]
        try:
            service_root_url = self._url(self.config.get("service_root_path", "/api/data/v9.2"))
            service_document = self._request_json("GET", service_root_url, operation="discover_service_root")
            entity_sets = []
            if isinstance(service_document, dict) and isinstance(service_document.get("value"), list):
                for item in service_document["value"][:50]:
                    if isinstance(item, dict):
                        entity_sets.append(
                            {
                                "name": item.get("name"),
                                "kind": item.get("kind"),
                                "url": item.get("url"),
                            }
                        )
            items.append(
                {
                    "type": "service_document",
                    "source": source,
                    "service_root": service_root_url,
                    "entity_set_count_preview": len(entity_sets),
                    "entity_sets_preview": entity_sets[:20],
                }
            )
        except Exception as exc:
            items.append(
                {
                    "type": "service_document_error",
                    "source": source,
                    "error": str(self._classify_exception(exc)),
                }
            )

        try:
            params = {
                "$select": "LogicalName,SchemaName,DisplayName,EntitySetName,ObjectTypeCode,PrimaryIdAttribute,PrimaryNameAttribute"
            }
            labels = self._coerce_list(self.config.get("label_languages"))
            if labels:
                params["LabelLanguages"] = ",".join(labels)
            metadata_url = self._entity_definitions_url()
            metadata_payload = self._request_json("GET", metadata_url, operation="discover_entity_definitions", params=params)
            entities = self._extract_records(metadata_payload)
            preview = []
            for item in entities[:25]:
                if isinstance(item, dict):
                    display_name = item.get("DisplayName") or {}
                    localized = None
                    if isinstance(display_name, dict):
                        localized = (display_name.get("UserLocalizedLabel") or {}).get("Label")
                    preview.append(
                        {
                            "logical_name": item.get("LogicalName"),
                            "schema_name": item.get("SchemaName"),
                            "display_name": localized,
                            "entity_set_name": item.get("EntitySetName"),
                            "primary_id_attribute": item.get("PrimaryIdAttribute"),
                            "primary_name_attribute": item.get("PrimaryNameAttribute"),
                        }
                    )
            items.append(
                {
                    "type": "entity_definitions",
                    "source": source,
                    "metadata_endpoint": self._append_query(metadata_url, params),
                    "entity_count_preview": len(entities),
                    "entities_preview": preview,
                }
            )
        except Exception as exc:
            items.append(
                {
                    "type": "entity_definitions_error",
                    "source": source,
                    "error": str(self._classify_exception(exc)),
                }
            )

        for logical_name in self.config.get("discover_entities", []):
            try:
                params = {"$select": "LogicalName,SchemaName,AttributeType,RequiredLevel,IsValidForRead,Targets"}
                labels = self._coerce_list(self.config.get("label_languages"))
                if labels:
                    params["LabelLanguages"] = ",".join(labels)
                url = self._attributes_url(logical_name)
                payload = self._request_json("GET", url, operation="discover_attributes", params=params)
                attributes = self._extract_records(payload)
                preview = []
                for attribute in attributes[:50]:
                    if isinstance(attribute, dict):
                        required_level = attribute.get("RequiredLevel") or {}
                        preview.append(
                            {
                                "logical_name": attribute.get("LogicalName"),
                                "schema_name": attribute.get("SchemaName"),
                                "attribute_type": attribute.get("AttributeType"),
                                "required_level": required_level.get("Value") if isinstance(required_level, dict) else required_level,
                                "is_valid_for_read": attribute.get("IsValidForRead"),
                                "targets": attribute.get("Targets"),
                            }
                        )
                items.append(
                    {
                        "type": "entity_attributes",
                        "source": source,
                        "entity": logical_name,
                        "attributes_endpoint": self._append_query(url, params),
                        "attribute_count_preview": len(attributes),
                        "attributes_preview": preview,
                    }
                )
            except Exception as exc:
                items.append(
                    {
                        "type": "entity_attributes_error",
                        "source": source,
                        "entity": logical_name,
                        "error": str(self._classify_exception(exc)),
                    }
                )
        return items

    def _preflight_connection(self) -> None:
        url = self._url(self.config.get("whoami_path", "/api/data/v9.2/WhoAmI"))
        self._request_json("GET", url, operation="connect_preflight")

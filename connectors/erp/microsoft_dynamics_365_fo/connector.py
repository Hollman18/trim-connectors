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


class MicrosoftDynamics365FoConnector(BaseConnector):
    connector_id = "microsoft_dynamics_365_fo"
    auth_type = "oauth2"
    category = "erp"
    timeout_seconds = 30
    max_retries = 3
    DEFAULT_PAGE_SIZE = 1000
    MAX_PAGE_SIZE = 10000
    DEFAULT_MAX_PAGES = 10

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._last_connect_error: Optional[Dict[str, Any]] = None

    def _coerce_int(self, value: Any, *, field: str, default: Optional[int] = None, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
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

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = self.resolve_config(config)
        normalized = dict(resolved)
        normalized["resource_url"] = str(normalized.get("resource_url") or normalized.get("base_url") or "").strip().rstrip("/")
        self.require(normalized, ["tenant_id", "client_id", "client_secret", "resource_url"])
        if not normalized["resource_url"].startswith(("https://", "http://")):
            raise ConfigError("resource_url must start with https:// or http://")

        normalized["authority_host"] = str(normalized.get("authority_host") or "https://login.microsoftonline.com").strip().rstrip("/")
        normalized["scope"] = str(normalized.get("scope") or f"{normalized['resource_url']}/.default").strip()
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds"), field="timeout_seconds", default=self.timeout_seconds, minimum=1, maximum=300)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries"), field="max_retries", default=self.max_retries, minimum=0, maximum=10)
        normalized["page_size"] = self._coerce_int(normalized.get("page_size"), field="page_size", default=self.DEFAULT_PAGE_SIZE, minimum=1, maximum=self.MAX_PAGE_SIZE)
        normalized["max_pages"] = self._coerce_int(normalized.get("max_pages"), field="max_pages", default=self.DEFAULT_MAX_PAGES, minimum=1, maximum=100)
        normalized["verify_tls"] = self._coerce_bool(normalized.get("verify_tls", True), field="verify_tls", default=True)
        normalized["metadata_path"] = str(normalized.get("metadata_path") or "/Metadata/DataEntities").strip() or "/Metadata/DataEntities"
        normalized["service_root_path"] = str(normalized.get("service_root_path") or "/data").strip() or "/data"
        normalized["user_agent"] = str(normalized.get("user_agent") or "trim-d365fo-connector/1.0")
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
            "url", "endpoint", "path", "entity", "key", "params", "select", "filter", "orderby", "expand", "count",
            "top", "skip", "cross_company", "company", "record_path", "max_pages", "dry_run"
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
        if isinstance(payload, dict):
            out = {}
            for key, value in payload.items():
                out[key] = "***" if key in {"client_secret", "access_token", "authorization"} and value else self._sanitize(value)
            return out
        if isinstance(payload, list):
            return [self._sanitize(item) for item in payload]
        return payload

    def _classify_exception(self, exc: Exception) -> Exception:
        if isinstance(exc, (ConfigError, AuthError, ReadError, DiscoverError, RateLimitError, PermanentConnectionError, TransientConnectionError)):
            return exc
        message = str(exc).lower()
        if any(marker in message for marker in ["401", "403", "unauthorized", "forbidden", "aadsts", "invalid_client"]):
            return AuthError(str(exc))
        if any(marker in message for marker in ["429", "too many requests", "rate limit"]):
            return RateLimitError(str(exc))
        if any(marker in message for marker in ["timeout", "timed out", "temporarily unavailable", "503", "502", "504", "connection reset"]):
            return TransientConnectionError(str(exc))
        return PermanentConnectionError(str(exc))

    def _build_session(self, access_token: str, config: Dict[str, Any]) -> requests.Session:
        session = requests.Session()
        session.headers.update(
            {
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
                "User-Agent": config["user_agent"],
            }
        )
        session.verify = config["verify_tls"]
        return session

    def _authority(self, config: Dict[str, Any]) -> str:
        return f"{config['authority_host']}/{config['tenant_id']}"

    def _odata_url(self, path: str) -> str:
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
            return self._odata_url(str(query["endpoint"]))
        if query.get("path"):
            return self._odata_url(str(query["path"]))

        entity = str(query.get("entity") or "").strip()
        if not entity:
            entity = "CustomersV3"
        key = query.get("key")
        path = f"{self.config['service_root_path'].strip('/')}/{entity}"
        if key not in (None, ""):
            path = f"{path}({key})"
        return self._odata_url(path)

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
        }.items():
            if query.get(source_key) not in (None, ""):
                params[odata_key] = query[source_key]

        if query.get("top") not in (None, ""):
            params["$top"] = self._coerce_int(query.get("top"), field="top", minimum=1, maximum=self.MAX_PAGE_SIZE)
        elif "$top" not in params and query.get("key") in (None, ""):
            params["$top"] = min(self.config.get("page_size", self.DEFAULT_PAGE_SIZE), self.MAX_PAGE_SIZE)

        if query.get("skip") not in (None, ""):
            params["$skip"] = self._coerce_int(query.get("skip"), field="skip", minimum=0)

        cross_company = query.get("cross_company")
        if cross_company is not None:
            params["cross-company"] = "true" if self._coerce_bool(cross_company, field="cross_company") else "false"
        elif "cross-company" not in params and self.config.get("cross_company") is not None:
            params["cross-company"] = "true" if self._coerce_bool(self.config.get("cross_company"), field="cross_company") else "false"

        company = query.get("company")
        if company:
            company_filter = f"dataAreaId eq '{company}'"
            if params.get("$filter"):
                params["$filter"] = f"({params['$filter']}) and ({company_filter})"
            else:
                params["$filter"] = company_filter
            params.setdefault("cross-company", "true")
        return params

    def _raise_for_response(self, response: Any, *, operation: str) -> None:
        status = int(getattr(response, "status_code", 0))
        if 200 <= status < 300:
            return
        text = getattr(response, "text", "") or ""
        details = {
            "status_code": status,
            "reason": getattr(response, "reason", ""),
            "url": getattr(response, "url", ""),
        }
        if status in {401, 403}:
            raise AuthError(f"{operation} failed with HTTP {status}", details=details)
        if status == 404:
            raise PermanentConnectionError(f"{operation} failed with HTTP 404", details=details)
        if status == 429:
            retry_after = None
            headers = getattr(response, "headers", {}) or {}
            if hasattr(headers, "get"):
                retry_after = headers.get("Retry-After")
            details["retry_after"] = retry_after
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

    def _request_json(self, method: str, url: str, *, operation: str, params: Optional[Dict[str, Any]] = None) -> Any:
        if not self.connected or not self.client:
            raise PermanentConnectionError("Connector is not connected")

        response, retry_meta = self.with_retry(
            lambda: self.client["session"].request(method=method, url=url, params=params, timeout=self.timeout_seconds)
        )
        self._raise_for_response(response, operation=operation)
        try:
            payload = response.json()
        except Exception as exc:
            raise PermanentConnectionError(f"{operation} returned a non-JSON response", details={"url": url}) from exc
        log_event(
            "info",
            f"d365fo.{operation}.success",
            connector=self.connector_id,
            url=url,
            params=params or {},
            retry=retry_meta,
        )
        return payload

    def _paginate(self, url: str, params: Dict[str, Any], *, record_path: Optional[str], max_pages: int) -> tuple[List[dict], Dict[str, Any]]:
        records: List[dict] = []
        visited_urls: List[str] = []
        pages = 0
        current_url = url
        current_params: Optional[Dict[str, Any]] = params

        while current_url and pages < max_pages:
            pages += 1
            visited_urls.append(current_url)
            payload = self._request_json("GET", current_url, operation="read", params=current_params)
            records.extend(self._extract_records(payload, record_path=record_path))
            next_link = payload.get("@odata.nextLink") if isinstance(payload, dict) else None
            current_url = next_link
            current_params = None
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
            self.source(host=normalized["resource_url"], source_type="erp", vendor="microsoft")

            if normalized.get("dry_run", False):
                self.client = {
                    "access_token": "dry-run",
                    "session": self._build_session("dry-run", normalized),
                    "token_type": "Bearer",
                }
                self.config = normalized
                self.connected = True
                return True

            msal = importlib.import_module("msal")
            app = msal.ConfidentialClientApplication(
                normalized["client_id"],
                authority=self._authority(normalized),
                client_credential=normalized["client_secret"],
            )
            token_result, retry_meta = self.with_retry(lambda: app.acquire_token_for_client(scopes=[normalized["scope"]]))
            access_token = token_result.get("access_token")
            if not access_token:
                error_message = token_result.get("error_description") or token_result.get("error") or "Failed to obtain access token"
                raise AuthError(error_message, details={"token_result": self._sanitize(token_result), "retry": retry_meta})

            self.client = {
                "access_token": access_token,
                "token_type": token_result.get("token_type", "Bearer"),
                "session": self._build_session(access_token, normalized),
            }
            self.config = normalized
            self.connected = True
            if not normalized.get("dry_run", False) and normalized.get("connect_preflight", False):
                self._preflight_connection()
            log_event(
                "info",
                "d365fo.connect.success",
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
                "d365fo.connect.failed",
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
        source = self._last_source or self.source(source_type="erp", vendor="microsoft")
        try:
            effective_query = self._apply_profile(dict(query or {}))
            if not effective_query.get("dry_run", False) and (not self.connected or not self.client):
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            record_path = effective_query.get("record_path")
            url = self._build_read_url(effective_query)
            params = self._build_read_params(effective_query)
            if effective_query.get("dry_run", False):
                return self.ok(
                    source,
                    "raw",
                    [{"url": self._append_query(url, params), "method": "GET", "mode": "dry_run"}],
                    {"request": {"url": self._append_query(url, params), "params": params}},
                    time.time() - start,
                )

            max_pages = self._coerce_int(effective_query.get("max_pages"), field="max_pages", default=self.config.get("max_pages", self.DEFAULT_MAX_PAGES), minimum=1, maximum=100)
            records, metadata = self._paginate(url, params, record_path=record_path, max_pages=max_pages)
            metadata.update({
                "entity": effective_query.get("entity"),
                "request_url": self._append_query(url, params),
                "record_path": record_path,
                "query_options": sorted(params.keys()),
                "cross_company": params.get("cross-company"),
                "company": effective_query.get("company"),
            })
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
        source = self._last_source or self.source(source_type="erp", vendor="microsoft")
        try:
            if not self.connected or not self.client:
                if self._last_connect_error:
                    return self.fail(source, self._last_connect_error["message"], time.time() - start, code=self._last_connect_error["code"], details=self._last_connect_error["details"])
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")
            if self.config.get("dry_run", False):
                return self.ok(source, "raw", [{"test": "configured", "mode": "dry_run"}], {}, time.time() - start)

            url = self._odata_url(self.config.get("service_root_path", "/data"))
            payload = self._request_json("GET", url, operation="test")
            entity_sets = []
            if isinstance(payload, dict):
                raw_sets = payload.get("value") or []
                if isinstance(raw_sets, list):
                    entity_sets = [item.get("name") if isinstance(item, dict) else str(item) for item in raw_sets[:10]]
            return self.ok(
                source,
                "raw",
                [{"test": "connected", "service_root": url, "entity_sets_preview": entity_sets}],
                {"entity_set_count_preview": len(entity_sets)},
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

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="erp", vendor="microsoft")
        items: List[dict] = []
        profiles = sorted((self.config.get("profiles") or {}).keys())
        if profiles:
            items.append({"type": "profiles", "source": source, "available_profiles": profiles})
        if not self.connected or not self.client:
            return items or [
                {
                    "type": "hint",
                    "source": source,
                    "message": "Connect first to inspect the OData service document and REST metadata endpoints.",
                }
            ]

        try:
            service_root_url = self._odata_url(self.config.get("service_root_path", "/data"))
            service_document = self._request_json("GET", service_root_url, operation="discover_service_root")
            entity_sets = []
            if isinstance(service_document, dict) and isinstance(service_document.get("value"), list):
                for item in service_document["value"][:50]:
                    if isinstance(item, dict):
                        entity_sets.append({
                            "name": item.get("name"),
                            "kind": item.get("kind"),
                            "url": item.get("url"),
                        })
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
            metadata_url = self._odata_url(self.config.get("metadata_path", "/Metadata/DataEntities"))
            metadata_payload = self._request_json("GET", metadata_url, operation="discover_metadata")
            entities = self._extract_records(metadata_payload)
            preview = []
            for item in entities[:25]:
                if isinstance(item, dict):
                    preview.append(
                        {
                            "name": item.get("Name") or item.get("PublicEntityName") or item.get("name"),
                            "public": item.get("IsPublic") if "IsPublic" in item else item.get("isPublic"),
                            "label": item.get("Label") or item.get("label"),
                            "data_source": item.get("DataSource") or item.get("dataSource"),
                        }
                    )
            items.append(
                {
                    "type": "rest_metadata",
                    "source": source,
                    "metadata_endpoint": metadata_url,
                    "entity_count_preview": len(entities),
                    "entities_preview": preview,
                }
            )
        except Exception as exc:
            items.append(
                {
                    "type": "rest_metadata_error",
                    "source": source,
                    "error": str(self._classify_exception(exc)),
                }
            )
        return items

    def _preflight_connection(self) -> None:
        service_root_url = self._odata_url(self.config.get("service_root_path", "/data"))
        self._request_json("GET", service_root_url, operation="connect_preflight")

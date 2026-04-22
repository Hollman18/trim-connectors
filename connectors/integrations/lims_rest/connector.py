from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin

from connectors.integrations.rest_api.connector import RESTAPIConnector
from core.errors import ConfigError, DiscoverError, ReadError


class LIMSRestConnector(RESTAPIConnector):
    connector_id = "lims_rest"
    auth_type = "apikey"
    category = "integrations"
    DEFAULT_SERVICE_DOCUMENT_PATH = "/"
    DEFAULT_METADATA_PATH = "/$metadata"
    DEFAULT_ENTITY_ALIASES = {
        "samples": "Samples",
        "results": "Results",
        "tests": "Tests",
        "orders": "Orders",
        "batches": "Batches",
        "instruments": "Instruments",
        "analyses": "Analyses",
        "methods": "Methods",
        "specifications": "Specifications",
        "products": "Products",
        "lots": "Lots",
    }

    def connect(self, config: dict) -> bool:
        normalized = self._normalize_lims_config(dict(config or {}))
        ok = super().connect(normalized)
        if ok:
            self.source(
                host=self.client["base_url"],
                source_type="lims",
                vendor=normalized.get("vendor", "generic_lims"),
                extra={
                    "api_style": normalized["api_style"],
                    "service_document_path": normalized["service_document_path"],
                    "metadata_document_path": normalized["metadata_document_path"],
                },
            )
        return ok

    def read(self, query: dict) -> dict:
        prepared = self._prepare_lims_query(dict(query or {}))
        payload = super().read(prepared)
        if payload.get("status") in {"ok", "partial"} and isinstance(payload.get("data"), dict):
            metadata = payload["data"].setdefault("metadata", {})
            metadata.setdefault("api_style", self.config.get("api_style", "auto"))
            metadata.setdefault("logical_entity", prepared.get("logical_entity") or prepared.get("profile"))
            metadata.setdefault("entity_set", prepared.get("entity_set"))
            metadata.setdefault("query_trace", self._query_trace(prepared))
            if prepared.get("profile"):
                metadata.setdefault("profile", prepared.get("profile"))
            if isinstance(payload["data"].get("records"), list):
                metadata.setdefault("record_count", len(payload["data"]["records"]))
        return payload

    def test(self) -> dict:
        if self.connected and self.config.get("dry_run", False):
            start = time.time()
            source = self._last_source or self.source(source_type="lims", vendor=self.config.get("vendor", "generic_lims"))
            return self.ok(
                source,
                "raw",
                [{
                    "test": "configured",
                    "base_url": self.client["base_url"],
                    "api_style": self.config.get("api_style", "auto"),
                    "service_document_path": self.config.get("service_document_path"),
                    "metadata_document_path": self.config.get("metadata_document_path"),
                }],
                {
                    "mode": "dry_run",
                    "profile_count": len((self.client or {}).get("profiles", {})),
                    "entity_set_count": len(self.config.get("entity_sets", [])),
                },
                time.time() - start,
            )
        return super().test()

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="lims", vendor=self.config.get("vendor", "generic_lims"))
        items: List[dict] = [{
            "type": "capabilities",
            "source": source,
            "api_style": self.config.get("api_style", "auto"),
            "supports": [
                "connect",
                "test",
                "read",
                "discover",
                "generic_rest_requests",
                "odata_query_options",
                "odata_nextlink_pagination",
                "entity_set_profiles",
                "service_document_summary",
                "metadata_document_summary",
                "openapi_summary_when_configured",
                "dry_run_request_preview",
            ],
            "notes": [
                "Modern LIMS northbound integrations are commonly exposed via REST/HTTP, often with OData conventions on top.",
                "Entity names, auth schemes, filters and published datasets vary by vendor and tenant, so remote discovery is best-effort rather than magical.",
            ],
        }]

        profile_names = sorted((self.client or {}).get("profiles", {}).keys()) if isinstance(self.client, dict) else []
        if profile_names:
            items.append({"type": "profiles", "available_profiles": profile_names, "source": source})

        entity_sets = list(self.config.get("entity_sets", [])) if isinstance(self.config, dict) else []
        if entity_sets:
            items.append({"type": "configured_entity_sets", "entity_sets": entity_sets, "source": source})

        if not self.connected or not self.client:
            items.append({
                "type": "limitations",
                "source": source,
                "note": "Connect first to probe service documents, metadata or OpenAPI discovery paths.",
            })
            return items

        try:
            success_count = 0
            error_count = 0
            if self.config.get("service_document_path"):
                request_spec = self._build_request_spec({
                    "path": self.config["service_document_path"],
                    "method": "GET",
                    "response_mode": "json",
                })
                try:
                    response = self._request_once(request_spec)
                    payload = self._normalize_response(response, request_spec)
                    items.append(self._summarize_service_document(payload, response))
                    success_count += 1
                except Exception as exc:
                    items.append({
                        "type": "service_document_error",
                        "path": self.config.get("service_document_path"),
                        "source": source,
                        "error": self._error_payload(exc),
                    })
                    error_count += 1

            if self.config.get("metadata_document_path"):
                request_spec = self._build_request_spec({
                    "path": self.config["metadata_document_path"],
                    "method": "GET",
                    "response_mode": "text",
                })
                try:
                    response = self._request_once(request_spec)
                    items.append(self._summarize_metadata_document(response))
                    success_count += 1
                except Exception as exc:
                    items.append({
                        "type": "metadata_document_error",
                        "path": self.config.get("metadata_document_path"),
                        "source": source,
                        "error": self._error_payload(exc),
                    })
                    error_count += 1

            openapi_path = self.config.get("openapi_path")
            if openapi_path and openapi_path not in {self.config.get("service_document_path"), self.config.get("metadata_document_path")}:
                request_spec = self._build_request_spec({"path": openapi_path, "method": "GET"})
                try:
                    response = self._request_once(request_spec)
                    payload = self._normalize_response(response, request_spec)
                    items.extend(self._discovery_items_from_payload(openapi_path, response, payload, source))
                    success_count += 1
                except Exception as exc:
                    items.append({
                        "type": "openapi_error",
                        "path": openapi_path,
                        "source": source,
                        "error": self._error_payload(exc),
                    })
                    error_count += 1
            items.append({
                "type": "discover_summary",
                "source": source,
                "success_count": success_count,
                "error_count": error_count,
                "profile_count": len(profile_names),
                "configured_entity_set_count": len(entity_sets),
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_lims_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        normalized = self._resolve_nested_env_values(dict(config or {}))
        base_url = str(normalized.get("base_url") or "").strip()
        service_root = str(normalized.get("service_root") or "").strip()
        if base_url and service_root:
            normalized["base_url"] = urljoin(f"{base_url.rstrip('/')}/", service_root.lstrip("/"))
        elif base_url:
            normalized["base_url"] = base_url.rstrip("/")

        api_style = str(normalized.get("api_style") or normalized.get("protocol") or "auto").strip().lower()
        if api_style not in {"auto", "odata", "rest", "openapi"}:
            raise ConfigError("api_style must be one of: auto, odata, rest, openapi")
        normalized["api_style"] = api_style
        normalized.setdefault("vendor", "generic_lims")
        normalized.setdefault("accept", "application/json;odata.metadata=minimal, application/json;q=0.9, application/xml;q=0.8, text/xml;q=0.8, text/plain;q=0.7, */*;q=0.5")
        normalized.setdefault("user_agent", "trim-lims-rest-connector/2.0")
        headers = self._coerce_optional_mapping(normalized.get("headers"), field="headers") or {}
        headers.setdefault("Accept", normalized["accept"])
        normalized["headers"] = headers
        normalized.setdefault("service_document_path", self.DEFAULT_SERVICE_DOCUMENT_PATH)
        normalized.setdefault("metadata_document_path", self.DEFAULT_METADATA_PATH)
        normalized.setdefault("healthcheck_path", normalized.get("service_document_path"))
        normalized.setdefault("healthcheck_method", "GET")

        if api_style in {"auto", "odata"}:
            normalized.setdefault("record_path", "value")
            normalized.setdefault("pagination", {
                "strategy": "next_url",
                "next_url_path": "@odata.nextLink",
                "max_pages": 10,
            })

        normalized["entity_sets"] = self._coerce_string_list(normalized.get("entity_sets"))
        normalized["profiles"] = self._merge_profiles(normalized)
        return normalized

    def _prepare_lims_query(self, query: Dict[str, Any]) -> Dict[str, Any]:
        prepared = self._resolve_nested_env_values(dict(query or {}))
        api_style = str((self.config or {}).get("api_style") or "auto").lower()
        if prepared.get("logical_entity") and not prepared.get("entity_set"):
            prepared["entity_set"] = self._entity_aliases().get(str(prepared["logical_entity"]).lower(), prepared["logical_entity"])

        if prepared.get("entity_set") and not prepared.get("path") and not prepared.get("endpoint") and not prepared.get("profile"):
            path = self._entity_path(
                str(prepared["entity_set"]),
                key=prepared.get("item_id") or prepared.get("entity_id") or prepared.get("key"),
                key_format=str(prepared.get("entity_key_format") or self.config.get("entity_key_format") or "auto"),
            )
            prepared["path"] = path
            prepared.setdefault("method", "GET")

        params = self._coerce_optional_mapping(prepared.get("params"), field="query.params") or {}
        odata_alias_map = {
            "select": "$select",
            "filter": "$filter",
            "expand": "$expand",
            "orderby": "$orderby",
            "search": "$search",
            "top": "$top",
            "skip": "$skip",
            "count": "$count",
            "apply": "$apply",
            "format": "$format",
        }
        for query_key, param_name in odata_alias_map.items():
            if prepared.get(query_key) not in (None, ""):
                value = prepared[query_key]
                if query_key == "count":
                    value = "true" if self._coerce_bool(value, field="count") else "false"
                params[param_name] = value
        if params:
            prepared["params"] = params

        if api_style in {"auto", "odata"}:
            prepared.setdefault("record_path", "value")
            prepared.setdefault("pagination", {
                "strategy": "next_url",
                "next_url_path": "@odata.nextLink",
                "max_pages": prepared.get("max_pages") or (self.config or {}).get("pagination", {}).get("max_pages", 10),
            })
        if prepared.get("max_pages") not in (None, ""):
            pagination = prepared.setdefault("pagination", {})
            pagination["max_pages"] = prepared.get("max_pages")
        return prepared

    def _entity_path(self, entity_set: str, *, key: Any = None, key_format: str = "auto") -> str:
        normalized = entity_set.strip().strip("/")
        if not normalized:
            raise ConfigError("entity_set cannot be empty")
        if key in (None, ""):
            return f"/{normalized}"
        return f"/{normalized}{self._format_odata_key(key, key_format=key_format)}"

    def _format_odata_key(self, value: Any, *, key_format: str = "auto") -> str:
        key_format = str(key_format or "auto").lower()
        raw_value = str(value)
        if key_format == "raw":
            return raw_value if raw_value.startswith("(") else f"({raw_value})"
        if key_format == "numeric":
            return f"({int(value)})"
        if key_format == "guid":
            return f"(guid'{quote(raw_value, safe='-')}')"
        if key_format == "string":
            escaped = raw_value.replace("'", "''")
            return f"('{escaped}')"
        if key_format != "auto":
            raise ConfigError("entity_key_format must be one of: auto, string, numeric, guid, raw")
        if isinstance(value, (int, float)) or re.fullmatch(r"-?\d+", raw_value):
            return f"({raw_value})"
        if re.fullmatch(r"[0-9a-fA-F-]{36}", raw_value):
            return f"(guid'{raw_value}')"
        escaped = raw_value.replace("'", "''")
        return f"('{escaped}')"

    def _merge_profiles(self, config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        explicit = self._coerce_optional_mapping(config.get("profiles"), field="profiles") or {}
        merged: Dict[str, Dict[str, Any]] = {str(k): dict(v) for k, v in explicit.items()}
        aliases = self._entity_aliases(config)
        entity_sets = self._coerce_string_list(config.get("entity_sets"))
        for alias, entity_name in aliases.items():
            if entity_sets and entity_name not in entity_sets:
                continue
            merged.setdefault(alias, {
                "path": f"/{entity_name}",
                "method": "GET",
                "record_path": "value",
                "pagination": {
                    "strategy": "next_url",
                    "next_url_path": "@odata.nextLink",
                    "max_pages": 10,
                },
            })
        return merged

    def _entity_aliases(self, config: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
        cfg = config or self.config or {}
        aliases = dict(self.DEFAULT_ENTITY_ALIASES)
        raw_aliases = cfg.get("entity_aliases")
        if raw_aliases not in (None, ""):
            aliases.update({str(k).lower(): str(v) for k, v in self._coerce_mapping(raw_aliases, field="entity_aliases").items()})
        for key in [
            "sample_entity_set",
            "result_entity_set",
            "test_entity_set",
            "order_entity_set",
            "batch_entity_set",
            "instrument_entity_set",
            "analysis_entity_set",
            "method_entity_set",
            "specification_entity_set",
            "product_entity_set",
            "lot_entity_set",
        ]:
            if cfg.get(key):
                aliases[key.replace("_entity_set", "").replace("_", "")] = str(cfg[key])
        return aliases

    def _coerce_string_list(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
            return [item.strip() for item in value.split(",") if item.strip()]
        raise ConfigError("Expected a string list or JSON array string")

    def _extract_path(self, payload: Any, path: str) -> Any:
        if isinstance(payload, dict) and path in payload:
            return payload[path]
        current = payload
        normalized = str(path).replace("[", ".").replace("]", "")
        remaining_parts = [part.strip() for part in normalized.split(".") if part.strip()]
        while remaining_parts:
            if isinstance(current, dict):
                joined_remaining = ".".join(remaining_parts)
                if joined_remaining in current:
                    return current[joined_remaining]
                matched = False
                for size in range(len(remaining_parts), 0, -1):
                    candidate = ".".join(remaining_parts[:size])
                    if candidate in current:
                        current = current[candidate]
                        remaining_parts = remaining_parts[size:]
                        matched = True
                        break
                if matched:
                    continue
                raise KeyError(path)
            if isinstance(current, list):
                try:
                    current = current[int(remaining_parts[0])]
                    remaining_parts = remaining_parts[1:]
                    continue
                except (ValueError, IndexError) as exc:
                    raise KeyError(path) from exc
            raise KeyError(path)
        return current

    def _extract_metadata(self, payload: Any, metadata_path: Optional[str]) -> Dict[str, Any]:
        metadata = super()._extract_metadata(payload, metadata_path)
        if isinstance(payload, dict):
            for key in ["@odata.count", "@odata.nextLink", "@odata.deltaLink", "@odata.context"]:
                if key in payload:
                    metadata[key] = payload[key]
        return metadata

    def _summarize_service_document(self, payload: Dict[str, Any], response: Any) -> Dict[str, Any]:
        records = payload.get("records") or []
        raw_doc = {}
        if records and isinstance(records[0], dict) and "name" in records[0] and "url" in records[0]:
            entity_sets = records
        else:
            try:
                raw_doc = response.json()
            except Exception:
                raw_doc = {}
            values = raw_doc.get("value") if isinstance(raw_doc, dict) else None
            entity_sets = values if isinstance(values, list) else records
        normalized_sets = []
        for item in entity_sets[:50]:
            if isinstance(item, dict):
                normalized_sets.append({
                    "name": item.get("name") or item.get("Name") or item.get("title") or item.get("url"),
                    "kind": item.get("kind") or item.get("Kind") or "EntitySet",
                    "url": item.get("url") or item.get("href") or item.get("name"),
                })
        return {
            "type": "odata_service_document",
            "status_code": response.status_code,
            "path": self.config.get("service_document_path"),
            "entity_set_count": len(normalized_sets),
            "entity_sets_preview": normalized_sets[:20],
        }

    def _summarize_metadata_document(self, response: Any) -> Dict[str, Any]:
        content = response.text or ""
        try:
            root = ET.fromstring(content)
        except Exception as exc:
            raise ReadError("Metadata document was not valid XML", details={"url": response.url}) from exc

        entity_sets: List[Dict[str, Any]] = []
        entity_types: List[str] = []
        complex_types: List[str] = []
        functions: List[str] = []
        for elem in root.iter():
            tag = elem.tag.split("}", 1)[-1]
            if tag == "EntitySet":
                entity_sets.append({
                    "name": elem.attrib.get("Name"),
                    "entity_type": elem.attrib.get("EntityType"),
                })
            elif tag == "EntityType":
                if elem.attrib.get("Name"):
                    entity_types.append(elem.attrib["Name"])
            elif tag == "ComplexType":
                if elem.attrib.get("Name"):
                    complex_types.append(elem.attrib["Name"])
            elif tag in {"FunctionImport", "ActionImport"}:
                if elem.attrib.get("Name"):
                    functions.append(elem.attrib["Name"])
        return {
            "type": "odata_metadata",
            "status_code": response.status_code,
            "path": self.config.get("metadata_document_path"),
            "entity_set_count": len(entity_sets),
            "entity_type_count": len(entity_types),
            "complex_type_count": len(complex_types),
            "function_count": len(functions),
            "entity_sets_preview": entity_sets[:20],
            "entity_types_preview": entity_types[:20],
        }

    def _query_trace(self, prepared: Dict[str, Any]) -> Dict[str, Any]:
        pagination = prepared.get("pagination") if isinstance(prepared.get("pagination"), dict) else {}
        return {
            "api_style": (self.config or {}).get("api_style", "auto"),
            "profile": prepared.get("profile"),
            "logical_entity": prepared.get("logical_entity"),
            "entity_set": prepared.get("entity_set"),
            "path": prepared.get("path") or prepared.get("endpoint"),
            "method": str(prepared.get("method") or "GET").upper(),
            "params_present": bool(prepared.get("params")),
            "odata_options": sorted([k for k in ["select", "filter", "expand", "orderby", "search", "top", "skip", "count", "apply"] if prepared.get(k) not in (None, "")]),
            "pagination_strategy": pagination.get("strategy"),
            "max_pages": pagination.get("max_pages"),
        }

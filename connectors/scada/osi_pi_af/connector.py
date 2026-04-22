from __future__ import annotations

from typing import Any, Dict, List

from connectors.scada.osisoft_pi.connector import OsisoftPiConnector
from core.errors import ConfigError, DiscoverError, ReadError


class OsiPiAfConnector(OsisoftPiConnector):
    """OSIsoft / AVEVA PI Asset Framework connector over PI Web API.

    This connector intentionally scopes PI System integration to AF-centric access:
    - AF server and AF database discovery
    - AF element and attribute browsing through PI Web API AF endpoints
    - AF Attribute path -> WebId resolution
    - current and recorded value reads for AF attributes through streams/streamsets

    The only intended remaining external dependency is a real PI Web API + AF
    environment with valid credentials and real AF content.
    """

    connector_id = "osi_pi_af"
    auth_type = "credentials"
    category = "scada"

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        aliased = dict(config or {})

        alias_map = {
            "pi_web_api_base_url": "base_url",
            "asset_framework_base_url": "base_url",
            "af_base_url": "base_url",
            "pi_web_api_host": "host",
            "asset_framework_host": "host",
            "af_host": "host",
            "piwebapi_path": "web_api_path",
            "asset_framework_web_api_path": "web_api_path",
            "af_web_api_path": "web_api_path",
            "af_server_name": "af_server",
            "asset_server": "af_server",
            "asset_server_name": "af_server",
            "database": "af_database",
            "asset_database": "af_database",
            "af_database_name": "af_database",
            "element": "default_element_path",
            "element_path": "default_element_path",
            "af_element": "default_element_path",
            "discover_element": "discover_element_path",
        }
        for source_key, target_key in alias_map.items():
            if aliased.get(target_key) in (None, "") and aliased.get(source_key) not in (None, ""):
                aliased[target_key] = aliased[source_key]

        aliased.setdefault("web_api_path", "/piwebapi")
        aliased.setdefault("discover_preview_limit", 25)
        aliased.setdefault("discover_search_max_count", 25)
        aliased.setdefault("discover_database_max_count", 50)
        aliased.setdefault("discover_element_max_count", 50)
        aliased.setdefault("discover_attribute_max_count", 100)
        aliased.setdefault("enforce_af_attribute_paths", True)
        aliased.setdefault("allow_pi_point_paths", False)
        aliased.setdefault("user_agent", "trim-connectors-osi-pi-af/1.0")

        normalized = super()._normalize_config(aliased)
        normalized["enforce_af_attribute_paths"] = self._coerce_bool(normalized.get("enforce_af_attribute_paths", True), field="enforce_af_attribute_paths")
        normalized["allow_pi_point_paths"] = self._coerce_bool(normalized.get("allow_pi_point_paths", False), field="allow_pi_point_paths")
        normalized["discover_database_max_count"] = self._coerce_int(normalized.get("discover_database_max_count", 50), field="discover_database_max_count", minimum=1, maximum=500)
        normalized["discover_element_max_count"] = self._coerce_int(normalized.get("discover_element_max_count", 50), field="discover_element_max_count", minimum=1, maximum=500)
        normalized["discover_attribute_max_count"] = self._coerce_int(normalized.get("discover_attribute_max_count", 100), field="discover_attribute_max_count", minimum=1, maximum=1000)
        normalized["af_server"] = self._optional_string(normalized.get("af_server"))
        normalized["af_database"] = self._optional_string(normalized.get("af_database"))
        normalized["default_element_path"] = self._optional_string(normalized.get("default_element_path"))
        normalized["discover_element_path"] = self._optional_string(normalized.get("discover_element_path"))
        normalized["assetdatabases_url"] = self._absolute_url(self._absolute_url(normalized["base_url"], normalized["web_api_path"]), "/assetdatabases")
        normalized["elements_url"] = self._absolute_url(self._absolute_url(normalized["base_url"], normalized["web_api_path"]), "/elements")
        return normalized

    def connect(self, config: dict) -> bool:
        ok = super().connect(config)
        if ok:
            self.client["assetdatabases_url"] = self.config["assetdatabases_url"]
            self.client["elements_url"] = self.config["elements_url"]
            self.source(
                host=self.config.get("base_url"),
                source_type="scada",
                vendor="osisoft_aveva",
                extra={
                    "product": "pi_asset_framework",
                    "integration": "pi_web_api_af",
                    "af_server": self.config.get("af_server"),
                    "af_database": self.config.get("af_database"),
                    "web_api_path": self.config.get("web_api_path"),
                    "auth_mode": self.config.get("auth_mode"),
                },
            )
        return ok

    def test(self) -> dict:
        payload = super().test()
        if payload.get("status") != "ok":
            return payload

        metadata = dict(payload.get("data", {}).get("metadata") or {})
        metadata["scope"] = self._scope_metadata()
        metadata["af_scope_config"] = {
            "af_server": self.config.get("af_server"),
            "af_database": self.config.get("af_database"),
            "default_element_path": self.config.get("default_element_path"),
            "allow_pi_point_paths": self.config.get("allow_pi_point_paths", False),
            "enforce_af_attribute_paths": self.config.get("enforce_af_attribute_paths", True),
        }
        payload["data"]["metadata"] = metadata
        if self.config.get("dry_run"):
            return payload

        records = list(payload.get("data", {}).get("records") or [])
        if not records:
            return payload

        record = dict(records[0])
        af_checks: Dict[str, Any] = {}

        try:
            if self.config.get("af_server"):
                af_server = self._resolve_asset_server(self.config["af_server"])
                af_checks["af_server"] = {
                    "name": af_server.get("Name"),
                    "web_id": af_server.get("WebId") or af_server.get("WebID"),
                }
            if self.config.get("af_server") and self.config.get("af_database"):
                af_database = self._resolve_asset_database(self.config["af_server"], self.config["af_database"])
                af_checks["af_database"] = {
                    "name": af_database.get("Name"),
                    "web_id": af_database.get("WebId") or af_database.get("WebID"),
                    "path": af_database.get("Path"),
                }
            if self.config.get("default_element_path"):
                element = self._resolve_element(self.config["default_element_path"])
                af_checks["default_element"] = {
                    "name": element.get("Name"),
                    "web_id": element.get("WebId") or element.get("WebID"),
                    "path": element.get("Path"),
                }
        except Exception as exc:
            af_checks["warning"] = self._error_payload(exc)

        record["af_scope_checked"] = bool(af_checks)
        metadata["af_checks"] = af_checks
        records[0] = record
        payload["data"]["records"] = records
        payload["data"]["metadata"] = metadata
        return payload

    def discover(self) -> List[dict]:
        source = self._last_source or self.source(
            host=self.config.get("base_url", "unknown"),
            source_type="scada",
            vendor="osisoft_aveva",
            extra={
                "product": "pi_asset_framework",
                "integration": "pi_web_api_af",
            },
        )
        items = super().discover()
        if items:
            items[0] = {
                "type": "notes",
                "source": source,
                "integration": "pi_web_api_af",
                "relation": [
                    "This connector intentionally covers PI Asset Framework through PI Web API AF endpoints, AF paths, attribute resolution and attribute-backed stream reads.",
                    "The realistic AF flow for this repo is assetservers -> assetdatabases -> elements -> attributes plus optional search/query, then value/history reads through streams/streamsets using attribute WebIds.",
                    "PI Data Archive point-centric usage is not the primary contract of osi_pi_af; use osisoft_pi when broad PI point scope is required.",
                ],
            }
        items.append({
            "type": "af_scope",
            "source": source,
            "af_server": self.config.get("af_server"),
            "af_database": self.config.get("af_database"),
            "default_element_path": self.config.get("default_element_path"),
            "discover_element_path": self.config.get("discover_element_path"),
            "allow_pi_point_paths": self.config.get("allow_pi_point_paths", False),
            "enforce_af_attribute_paths": self.config.get("enforce_af_attribute_paths", True),
        })
        if not self.connected or not self.client or self.config.get("dry_run"):
            return items

        try:
            af_server = self.config.get("af_server")
            af_database = self.config.get("af_database")
            discover_element_path = self.config.get("discover_element_path") or self.config.get("default_element_path")

            if af_server:
                server_info = self._resolve_asset_server(af_server)
                databases = self._list_asset_databases(server_info)
                items.append({
                    "type": "asset_databases",
                    "source": source,
                    "af_server": server_info.get("Name") or af_server,
                    "items": databases[: int(self.config.get("discover_preview_limit", 25))],
                    "metadata": {"count": len(databases), "max_count": int(self.config.get("discover_database_max_count", 50))},
                })

            if af_server and af_database:
                database_info = self._resolve_asset_database(af_server, af_database)
                elements = self._list_database_elements(database_info)
                items.append({
                    "type": "elements",
                    "source": source,
                    "af_server": af_server,
                    "af_database": database_info.get("Name") or af_database,
                    "items": elements[: int(self.config.get("discover_preview_limit", 25))],
                    "metadata": {"count": len(elements), "database_path": database_info.get("Path"), "max_count": int(self.config.get("discover_element_max_count", 50))},
                })

            if discover_element_path:
                element = self._resolve_element(discover_element_path)
                attributes = self._list_element_attributes(element)
                items.append({
                    "type": "attributes",
                    "source": source,
                    "element": {
                        "name": element.get("Name"),
                        "path": element.get("Path"),
                        "web_id": element.get("WebId") or element.get("WebID"),
                    },
                    "items": attributes[: int(self.config.get("discover_preview_limit", 25))],
                    "metadata": {"count": len(attributes), "max_count": int(self.config.get("discover_attribute_max_count", 100))},
                })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        effective = super()._normalize_query(query)
        if effective.get("operation") in {"current", "history"}:
            normalized_targets = []
            for item in effective.get("targets", []):
                target = dict(item)
                if target.get("web_id"):
                    normalized_targets.append(target)
                    continue
                path = str(target.get("path") or "").strip()
                if not path:
                    raise ConfigError("Target path is empty")
                inferred = str(target.get("resource_type") or self._infer_resource_type(path))
                if self.config.get("enforce_af_attribute_paths", True) and not self.config.get("allow_pi_point_paths", False) and "|" not in path:
                    raise ConfigError(
                        "osi_pi_af expects AF attribute paths like \\\\AFSERVER\\Database\\Element|Attribute; "
                        "set allow_pi_point_paths=true only if you explicitly want mixed PI point handling"
                    )
                if inferred == "point" and self.config.get("allow_pi_point_paths", False):
                    target["resource_type"] = "point"
                else:
                    target["resource_type"] = "attribute"
                normalized_targets.append(target)
            effective["targets"] = normalized_targets
        return effective

    def _infer_resource_type(self, path: str) -> str:
        text = str(path)
        if "|" in text:
            return "attribute"
        if self.config.get("allow_pi_point_paths", False):
            return super()._infer_resource_type(path)
        return "attribute"

    def _resolve_asset_server(self, af_server: str) -> Dict[str, Any]:
        path = af_server if str(af_server).startswith("\\") else f"\\\\{str(af_server).lstrip('\\')}"
        response = self._request_once(
            "GET",
            self.client["assetservers_url"],
            params={"path": path, "selectedFields": "WebId;Name;Path;Links.AssetDatabases"},
            allowed_statuses={200},
            operation="resolve_asset_server",
        )
        payload = self._normalize_response(response)
        if not isinstance(payload, dict) or not (payload.get("WebId") or payload.get("WebID")):
            raise ReadError(f"PI Web API did not return an AF server for path: {path}")
        return payload

    def _resolve_asset_database(self, af_server: str, af_database: str) -> Dict[str, Any]:
        server_path = af_server if str(af_server).startswith("\\") else f"\\\\{str(af_server).lstrip('\\')}"
        db_segment = str(af_database).strip("\\")
        path = f"{server_path}\\{db_segment}"
        response = self._request_once(
            "GET",
            self.client["assetdatabases_url"],
            params={"path": path, "selectedFields": "WebId;Name;Path;Links.Elements"},
            allowed_statuses={200},
            operation="resolve_asset_database",
        )
        payload = self._normalize_response(response)
        if not isinstance(payload, dict) or not (payload.get("WebId") or payload.get("WebID")):
            raise ReadError(f"PI Web API did not return an AF database for path: {path}")
        return payload

    def _resolve_element(self, element_path: str) -> Dict[str, Any]:
        response = self._request_once(
            "GET",
            self.client["elements_url"],
            params={"path": str(element_path), "selectedFields": "WebId;Name;Path;Links.Attributes"},
            allowed_statuses={200},
            operation="resolve_element",
        )
        payload = self._normalize_response(response)
        if not isinstance(payload, dict) or not (payload.get("WebId") or payload.get("WebID")):
            raise ReadError(f"PI Web API did not return an AF element for path: {element_path}")
        return payload

    def _list_asset_databases(self, asset_server: Dict[str, Any]) -> List[Dict[str, Any]]:
        web_id = asset_server.get("WebId") or asset_server.get("WebID")
        if not web_id:
            raise ReadError("AF server WebId is missing")
        response = self._request_once(
            "GET",
            self._absolute_url(self.client["assetservers_url"], f"/{web_id}/assetdatabases"),
            params={"maxCount": int(self.config.get("discover_database_max_count", 50)), "selectedFields": "Items.WebId;Items.Name;Items.Path"},
            allowed_statuses={200},
            operation="discover_asset_databases",
        )
        payload = self._normalize_response(response)
        return self._extract_items(payload)

    def _list_database_elements(self, asset_database: Dict[str, Any]) -> List[Dict[str, Any]]:
        web_id = asset_database.get("WebId") or asset_database.get("WebID")
        if not web_id:
            raise ReadError("AF database WebId is missing")
        response = self._request_once(
            "GET",
            self._absolute_url(self.client["assetdatabases_url"], f"/{web_id}/elements"),
            params={"maxCount": int(self.config.get("discover_element_max_count", 50)), "selectedFields": "Items.WebId;Items.Name;Items.Path"},
            allowed_statuses={200},
            operation="discover_elements",
        )
        payload = self._normalize_response(response)
        return self._extract_items(payload)

    def _list_element_attributes(self, element: Dict[str, Any]) -> List[Dict[str, Any]]:
        web_id = element.get("WebId") or element.get("WebID")
        if not web_id:
            raise ReadError("AF element WebId is missing")
        response = self._request_once(
            "GET",
            self._absolute_url(self.client["elements_url"], f"/{web_id}/attributes"),
            params={"maxCount": int(self.config.get("discover_attribute_max_count", 100)), "selectedFields": "Items.WebId;Items.Name;Items.Path;Items.Type;Items.CategoryNames"},
            allowed_statuses={200},
            operation="discover_attributes",
        )
        payload = self._normalize_response(response)
        return self._extract_items(payload)

    def _scope_metadata(self) -> Dict[str, Any]:
        scope = super()._scope_metadata()
        scope.update({
            "integration": "pi_web_api_af",
            "product": "pi_asset_framework",
            "af_server": self.config.get("af_server"),
            "af_database": self.config.get("af_database"),
            "allow_pi_point_paths": self.config.get("allow_pi_point_paths", False),
            "enforce_af_attribute_paths": self.config.get("enforce_af_attribute_paths", True),
        })
        return scope

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from connectors.ot.opcua.connector import OPCUAConnector
from core.errors import ConfigError, DiscoverError
from core.logging import log_event


class HoneywellExperionConnector(OPCUAConnector):
    """Honeywell Experion connector over northbound OPC UA.

    Local scope deliberately covered:
    - Honeywell Experion PKS / Experion LX style deployments that expose a standard OPC UA server endpoint
    - connection/auth/security setup for that OPC UA endpoint
    - current tag/point reads by node id or point aliases
    - bounded browse/discovery from configured roots
    - optional CSV/JSON point catalogs for point-name/alias -> node-id resolution and metadata enrichment

    Explicitly out of local scope:
    - proprietary Honeywell engineering/admin APIs
    - historian-specific APIs (e.g. PHD/uniformance-style paths)
    - alarm/event, write/command, subscription workflows
    - validation against a real Experion deployment from this environment
    """

    connector_id = "honeywell_experion"
    auth_type = "credentials"
    category = "plc"
    timeout_seconds = 15
    max_retries = 2

    DEFAULT_PORT = 4840
    DEFAULT_PATH = ""
    DEFAULT_BROWSE_ROOT = "i=85"
    SUPPORTED_FAMILIES = {"experion_pks", "experion_lx", "experion_server", "unknown"}
    SUPPORTED_INTEGRATION_MODES = {"opcua"}

    def __init__(self) -> None:
        super().__init__()
        self._tag_catalog: List[Dict[str, Any]] = []
        self._catalog_indexes: Dict[str, Dict[str, Dict[str, Any]]] = {
            "point_name": {},
            "node_id": {},
            "point_path": {},
            "alias": {},
        }

    def connect(self, config: dict) -> bool:
        try:
            prepared = self._normalize_experion_config(config)
            self._tag_catalog, self._catalog_indexes = self._load_tag_catalog(prepared)
            if isinstance(prepared.get("profiles"), dict):
                prepared["profiles"] = self._normalize_profiles(prepared["profiles"])
            prepared.setdefault("vendor", "honeywell")
            prepared.setdefault("application_name", "trim-connectors-honeywell-experion")
            prepared.setdefault("application_uri", "urn:trim-connectors:honeywell:experion")

            connected = super().connect(prepared)
            if connected:
                self.config["experion_family"] = prepared["experion_family"]
                self.config["integration_mode"] = prepared["integration_mode"]
                self.config["site"] = prepared.get("site")
                self.config["system"] = prepared.get("system")
                self.config["cluster"] = prepared.get("cluster")
                self.config["point_namespace_hint"] = prepared.get("point_namespace_hint")
                self.config["asset"] = prepared.get("asset")
                self.config["catalog_records"] = len(self._tag_catalog)
                self.config["catalog_preview_limit"] = prepared.get("catalog_preview_limit", 50)
                self.config["catalog_case_sensitive"] = prepared.get("catalog_case_sensitive", False)
                self._last_source = self.source(
                    host=self.config.get("endpoint"),
                    source_type="plc",
                    vendor="honeywell",
                    extra={
                        "protocol": "opcua",
                        "product": "experion",
                        "experion_family": self.config.get("experion_family"),
                        "integration_mode": self.config.get("integration_mode"),
                        "site": self.config.get("site"),
                        "system": self.config.get("system"),
                        "cluster": self.config.get("cluster"),
                        "port": self.config.get("port"),
                        "security_mode": self.config.get("security_mode"),
                        "security_policy": self.config.get("security_policy"),
                        "catalog_records": len(self._tag_catalog),
                    },
                )
                log_event(
                    "info",
                    "honeywell_experion.connect.configured",
                    connector=self.connector_id,
                    endpoint=self.config.get("endpoint"),
                    experion_family=self.config.get("experion_family"),
                    integration_mode=self.config.get("integration_mode"),
                    site=self.config.get("site"),
                    system=self.config.get("system"),
                    cluster=self.config.get("cluster"),
                    catalog_records=len(self._tag_catalog),
                )
            return connected
        except Exception as exc:
            log_event(
                "error",
                "honeywell_experion.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_config(config),
            )
            self.connected = False
            self.client = None
            self.config = {}
            self._tag_catalog = []
            self._catalog_indexes = {"point_name": {}, "node_id": {}, "point_path": {}, "alias": {}}
            return False

    def read(self, query: dict) -> dict:
        normalized = self._normalize_read_query(query)
        payload = super().read(normalized)
        data = payload.get("data") or {}
        records = data.get("records") or []
        for record in records:
            entry = self._lookup_catalog_entry(
                node_id=record.get("node_id"),
                point_name=record.get("tag") or record.get("point_name"),
                point_path=record.get("point_path"),
            )
            if not entry:
                continue
            record.setdefault("point_name", entry.get("point_name") or entry.get("tag"))
            record.setdefault("tag", entry.get("point_name") or entry.get("tag"))
            record.setdefault("point_path", entry.get("point_path"))
            record.setdefault("description", entry.get("description"))
            record.setdefault("area", entry.get("area"))
            record.setdefault("unit", entry.get("unit"))
            record.setdefault("controller", entry.get("controller"))
            record.setdefault("asset_path", entry.get("asset_path"))
            record.setdefault("point_type", entry.get("point_type"))
            record.setdefault("engineering_unit", entry.get("engineering_unit"))
            record.setdefault("history_enabled", entry.get("history_enabled"))
            aliases = entry.get("aliases") or []
            if aliases:
                record.setdefault("aliases", aliases)
        metadata = data.get("metadata")
        if isinstance(metadata, dict):
            metadata.setdefault("coverage", "opcua_northbound_points")
            metadata.setdefault("catalog_records", len(self._tag_catalog))
            metadata.setdefault("point_namespace_hint", self.config.get("point_namespace_hint"))
        return payload

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(
            source_type="plc",
            vendor="honeywell",
            extra={"protocol": "opcua", "product": "experion"},
        )
        try:
            payload = super().test()
            if payload.get("status") != "ok":
                return payload
            records = list(payload.get("data", {}).get("records") or [])
            if records:
                records[0].update(
                    {
                        "product": "Honeywell Experion",
                        "experion_family": self.config.get("experion_family"),
                        "integration_mode": self.config.get("integration_mode"),
                        "site": self.config.get("site"),
                        "system": self.config.get("system"),
                        "cluster": self.config.get("cluster"),
                        "catalog_records": len(self._tag_catalog),
                    }
                )
            metadata = dict(payload.get("data", {}).get("metadata") or {})
            metadata.update(
                {
                    "coverage": "opcua_northbound_points",
                    "catalog_records": len(self._tag_catalog),
                    "point_namespace_hint": self.config.get("point_namespace_hint"),
                    "excluded": [
                        "proprietary_honeywell_admin_apis",
                        "historian_specific_apis",
                        "writes_commands_subscriptions",
                    ],
                }
            )
            if self._tag_catalog:
                metadata["catalog_preview"] = self._tag_catalog[: min(5, len(self._tag_catalog))]
            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(
            source_type="plc",
            vendor="honeywell",
            extra={"protocol": "opcua", "product": "experion"},
        )
        static_notes = {
            "type": "notes",
            "source": source,
            "product": "Honeywell Experion",
            "transport": "OPC UA",
            "coverage": {
                "implemented": [
                    "Experion deployments exposing a standard OPC UA endpoint",
                    "browse/read of point-like nodes through the OPC UA namespace",
                    "bounded discovery from configured roots",
                    "optional CSV/JSON point catalogs for point-name and alias resolution",
                ],
                "not_implemented": [
                    "Honeywell proprietary engineering/configuration APIs",
                    "historian-native APIs and report models",
                    "alarm/event or command/write workflows",
                ],
            },
            "relation": [
                "This connector intentionally targets the most defensible northbound integration path for Experion in this repo: standard OPC UA exposure.",
                "It should be used when Honeywell Experion PKS/LX or an adjacent Honeywell gateway/server exposes process points via OPC UA.",
                "If the target requirement is historian-native extraction, alarm/event handling, engineering metadata sync or proprietary Honeywell workflows, that is outside this connector's promised scope.",
            ],
        }

        items = [static_notes]
        if self.config:
            items.append(
                {
                    "type": "configuration",
                    "source": source,
                    "endpoint": self.config.get("endpoint"),
                    "experion_family": self.config.get("experion_family"),
                    "integration_mode": self.config.get("integration_mode"),
                    "site": self.config.get("site"),
                    "system": self.config.get("system"),
                    "cluster": self.config.get("cluster"),
                    "browse_root_node_ids": self.config.get("browse_root_node_ids"),
                    "point_namespace_hint": self.config.get("point_namespace_hint"),
                    "catalog_records": len(self._tag_catalog),
                }
            )
        if self._tag_catalog:
            items.append(
                {
                    "type": "catalog_preview",
                    "source": source,
                    "count": len(self._tag_catalog),
                    "items": self._tag_catalog[: int(self.config.get("catalog_preview_limit", 50) or 50)],
                }
            )

        if self.config.get("dry_run"):
            live_items = super().discover()
            for item in live_items:
                if item.get("type") == "notes":
                    continue
                browse_metadata = item.get("metadata") if item.get("type") == "browse_preview" else None
                if isinstance(browse_metadata, dict):
                    browse_metadata.setdefault("coverage", "opcua_northbound_points")
                    browse_metadata.setdefault("point_namespace_hint", self.config.get("point_namespace_hint"))
                items.append(item)
            return items

        try:
            live_items = super().discover()
            for item in live_items:
                if item.get("type") == "notes":
                    continue
                browse_metadata = item.get("metadata") if item.get("type") == "browse_preview" else None
                if isinstance(browse_metadata, dict):
                    browse_metadata.setdefault("coverage", "opcua_northbound_points")
                    browse_metadata.setdefault("point_namespace_hint", self.config.get("point_namespace_hint"))
                items.append(item)
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _normalize_experion_config(self, config: dict) -> Dict[str, Any]:
        prepared = dict(config or {})
        if prepared.get("server") and not prepared.get("host"):
            prepared["host"] = prepared["server"]
        if prepared.get("node") and not prepared.get("host"):
            prepared["host"] = prepared["node"]
        if prepared.get("opcua_endpoint") and not prepared.get("endpoint"):
            prepared["endpoint"] = prepared["opcua_endpoint"]
        if prepared.get("cluster_name") and not prepared.get("cluster"):
            prepared["cluster"] = prepared["cluster_name"]
        if prepared.get("system_name") and not prepared.get("system"):
            prepared["system"] = prepared["system_name"]
        if prepared.get("plant") and not prepared.get("site"):
            prepared["site"] = prepared["plant"]

        family = str(prepared.get("experion_family") or prepared.get("family") or "experion_pks").strip().lower().replace("-", "_")
        if family not in self.SUPPORTED_FAMILIES:
            raise ConfigError("experion_family must be one of: experion_pks, experion_lx, experion_server, unknown")
        prepared["experion_family"] = family

        integration_mode = str(prepared.get("integration_mode") or "opcua").strip().lower()
        if integration_mode not in self.SUPPORTED_INTEGRATION_MODES:
            raise ConfigError("integration_mode must be opcua")
        prepared["integration_mode"] = integration_mode

        prepared["point_namespace_hint"] = self._optional_string(prepared.get("point_namespace_hint") or prepared.get("namespace_hint"))
        prepared["site"] = self._optional_string(prepared.get("site"))
        prepared["system"] = self._optional_string(prepared.get("system"))
        prepared["cluster"] = self._optional_string(prepared.get("cluster"))
        prepared.setdefault("asset", prepared.get("system") or prepared.get("cluster") or prepared.get("site") or "experion")
        prepared.setdefault("port", self.DEFAULT_PORT)
        prepared.setdefault("browse_root_node_ids", [self.DEFAULT_BROWSE_ROOT])
        prepared.setdefault("browse_max_depth", 2)
        prepared.setdefault("browse_max_children", 50)
        prepared.setdefault("discover_max_nodes", 200)
        prepared.setdefault("read_max_nodes", 100)
        prepared.setdefault("catalog_preview_limit", 50)
        prepared.setdefault("catalog_case_sensitive", False)
        prepared.setdefault("catalog_delimiter", ",")
        prepared.setdefault("catalog_format", "auto")

        profiles = prepared.get("profiles")
        if isinstance(profiles, str) and profiles.strip():
            try:
                profiles = json.loads(profiles)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be a mapping or JSON object string") from exc
        if isinstance(profiles, dict):
            prepared["profiles"] = self._normalize_profiles(profiles)
        elif profiles not in (None, ""):
            raise ConfigError("profiles must be an object keyed by profile name")

        catalog_path = prepared.get("tag_catalog_path") or prepared.get("dictionary_path") or prepared.get("point_catalog_path")
        if catalog_path and not Path(str(catalog_path)).exists():
            raise ConfigError(f"tag catalog file not found: {catalog_path}")
        catalog_format = str(prepared.get("catalog_format", "auto")).lower()
        if catalog_format not in {"auto", "csv", "json"}:
            raise ConfigError("catalog_format must be auto, csv or json")
        return prepared

    def _normalize_profiles(self, profiles: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        normalized: Dict[str, Dict[str, Any]] = {}
        allowed_keys = {
            "domain",
            "dry_run",
            "node_id",
            "node_ids",
            "tag",
            "tags",
            "point_name",
            "point_names",
            "point_id",
            "point_ids",
            "point_path",
            "point_paths",
        }
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed_keys)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            item = self._normalize_read_query(profile)
            normalized[str(name)] = item
        return normalized

    def _normalize_read_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        if effective.get("point_name") is not None and effective.get("node_id") is None:
            resolved = self._resolve_reference(point_name=str(effective.pop("point_name")))
            effective["node_id"] = resolved["node_id"]
            effective.setdefault("tag", resolved.get("point_name"))
            effective.setdefault("point_path", resolved.get("point_path"))
        if effective.get("point_id") is not None and effective.get("node_id") is None:
            effective["node_id"] = str(effective.pop("point_id"))
        if effective.get("point_names") is not None and effective.get("node_ids") is None:
            point_names = effective.pop("point_names") or []
            if isinstance(point_names, str):
                try:
                    point_names = json.loads(point_names)
                except json.JSONDecodeError:
                    point_names = [part.strip() for part in point_names.split(",") if part.strip()]
            resolved = [self._resolve_reference(point_name=str(value)) for value in point_names if value not in (None, "")]
            effective["node_ids"] = [item["node_id"] for item in resolved]
            if resolved:
                effective.setdefault("tags", [item.get("point_name") for item in resolved if item.get("point_name")])
        if effective.get("point_ids") is not None and effective.get("node_ids") is None:
            effective["node_ids"] = effective.pop("point_ids")
        if effective.get("point_path") is not None and effective.get("node_id") is None:
            resolved = self._resolve_reference(point_path=str(effective.pop("point_path")))
            effective["node_id"] = resolved["node_id"]
            effective.setdefault("tag", resolved.get("point_name") or resolved.get("point_path"))
            effective["point_path"] = resolved.get("point_path")
        if effective.get("point_paths") is not None and effective.get("node_ids") is None:
            point_paths = effective.pop("point_paths") or []
            if isinstance(point_paths, str):
                try:
                    point_paths = json.loads(point_paths)
                except json.JSONDecodeError:
                    point_paths = [part.strip() for part in point_paths.split(",") if part.strip()]
            resolved = [self._resolve_reference(point_path=str(value)) for value in point_paths if value not in (None, "")]
            effective["node_ids"] = [item["node_id"] for item in resolved]
            if resolved:
                effective.setdefault("tags", [item.get("point_name") or item.get("point_path") for item in resolved if item.get("point_name") or item.get("point_path")])
        if effective.get("tag") is not None and effective.get("node_id") is None:
            resolved = self._resolve_reference(point_name=str(effective["tag"]))
            effective["node_id"] = resolved["node_id"]
            effective["tag"] = resolved.get("point_name") or effective["tag"]
            effective.setdefault("point_path", resolved.get("point_path"))
        if effective.get("tags") is not None and effective.get("node_ids") is None:
            tags = effective.get("tags")
            if isinstance(tags, str):
                try:
                    tags = json.loads(tags)
                except json.JSONDecodeError:
                    tags = [part.strip() for part in tags.split(",") if part.strip()]
            resolved = [self._resolve_reference(point_name=str(value)) for value in (tags or []) if value not in (None, "")]
            effective["node_ids"] = [item["node_id"] for item in resolved]
            effective["tags"] = [item.get("point_name") or item.get("node_id") for item in resolved]

        if effective.get("node_id") not in (None, ""):
            resolved = self._resolve_reference(point_name=str(effective["node_id"]))
            effective["node_id"] = resolved.get("node_id") or effective["node_id"]
            effective.setdefault("tag", resolved.get("point_name"))
            effective.setdefault("point_path", resolved.get("point_path"))
        if effective.get("node_ids") not in (None, ""):
            node_ids = effective.get("node_ids")
            if isinstance(node_ids, str):
                try:
                    node_ids = json.loads(node_ids)
                except json.JSONDecodeError:
                    node_ids = [part.strip() for part in node_ids.split(",") if part.strip()]
            resolved = [self._resolve_reference(point_name=str(value)) for value in (node_ids or []) if value not in (None, "")]
            effective["node_ids"] = [item.get("node_id") or item.get("point_name") for item in resolved]
            if resolved:
                effective.setdefault("tags", [item.get("point_name") or item.get("node_id") for item in resolved])
        return effective

    def _resolve_reference(self, *, point_name: Optional[str] = None, point_path: Optional[str] = None) -> Dict[str, Any]:
        entry = self._lookup_catalog_entry(point_name=point_name, point_path=point_path)
        if entry:
            return {
                "node_id": entry.get("node_id") or point_name or point_path,
                "point_name": entry.get("point_name") or point_name or point_path,
                "point_path": entry.get("point_path"),
            }
        fallback = point_name or point_path
        return {"node_id": fallback, "point_name": point_name or point_path, "point_path": point_path}

    def _load_tag_catalog(self, config: Dict[str, Any]) -> tuple[List[Dict[str, Any]], Dict[str, Dict[str, Dict[str, Any]]]]:
        path_value = config.get("tag_catalog_path") or config.get("dictionary_path") or config.get("point_catalog_path")
        if not path_value:
            return [], {"point_name": {}, "node_id": {}, "point_path": {}, "alias": {}}
        path = Path(str(path_value))
        catalog_format = str(config.get("catalog_format", "auto")).lower()
        if catalog_format == "auto":
            catalog_format = "json" if path.suffix.lower() == ".json" else "csv"
        if catalog_format == "json":
            raw = json.loads(path.read_text())
            if isinstance(raw, dict):
                raw = raw.get("records") or raw.get("items") or []
            if not isinstance(raw, list):
                raise ConfigError("JSON tag catalog must be a list or an object with records/items")
            rows = [self._normalize_catalog_record(item) for item in raw if isinstance(item, dict)]
        else:
            delimiter = str(config.get("catalog_delimiter", ",") or ",")
            with path.open(newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle, delimiter=delimiter)
                rows = [self._normalize_catalog_record(dict(row)) for row in reader]
        rows = [row for row in rows if row.get("point_name") or row.get("node_id") or row.get("point_path")]
        indexes: Dict[str, Dict[str, Dict[str, Any]]] = {"point_name": {}, "node_id": {}, "point_path": {}, "alias": {}}
        case_sensitive = bool(config.get("catalog_case_sensitive", False))
        for row in rows:
            for key_name in ("point_name", "node_id", "point_path"):
                value = row.get(key_name)
                if not value:
                    continue
                indexes[key_name].setdefault(self._catalog_key(value, case_sensitive), row)
            for alias in row.get("aliases") or []:
                indexes["alias"].setdefault(self._catalog_key(alias, case_sensitive), row)
        return rows, indexes

    def _normalize_catalog_record(self, row: Dict[str, Any]) -> Dict[str, Any]:
        normalized = {str(k).strip(): self._optional_string(v) for k, v in row.items()}
        point_name = normalized.get("point_name") or normalized.get("tag") or normalized.get("name") or normalized.get("point") or normalized.get("alias")
        point_path = normalized.get("point_path") or normalized.get("path") or normalized.get("asset_path") or normalized.get("qualified_name")
        node_id = normalized.get("node_id") or normalized.get("opc_item_path") or normalized.get("opc_path") or normalized.get("item") or normalized.get("item_id")
        aliases = self._parse_aliases(normalized.get("aliases") or normalized.get("alternate_names") or normalized.get("synonyms"))
        return {
            "point_name": point_name,
            "tag": point_name,
            "point_path": point_path,
            "node_id": node_id,
            "description": normalized.get("description") or normalized.get("comment"),
            "area": normalized.get("area") or normalized.get("group") or normalized.get("plant_area"),
            "unit": normalized.get("unit") or normalized.get("process_unit"),
            "controller": normalized.get("controller") or normalized.get("controller_name") or normalized.get("server"),
            "asset_path": normalized.get("asset_path") or point_path,
            "point_type": normalized.get("point_type") or normalized.get("type") or normalized.get("parameter_type"),
            "engineering_unit": normalized.get("engineering_unit") or normalized.get("eu"),
            "history_enabled": normalized.get("history_enabled") or normalized.get("historized"),
            "aliases": aliases,
            "raw": normalized,
        }

    def _lookup_catalog_entry(self, *, node_id: Optional[str] = None, point_name: Optional[str] = None, point_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
        case_sensitive = bool(self.config.get("catalog_case_sensitive", False))
        for index_name, value in (("node_id", node_id), ("point_name", point_name), ("point_path", point_path), ("alias", point_name), ("alias", point_path)):
            if not value:
                continue
            entry = self._catalog_indexes.get(index_name, {}).get(self._catalog_key(value, case_sensitive))
            if entry:
                return entry
        return None

    def _catalog_key(self, value: Any, case_sensitive: bool) -> str:
        text = str(value)
        return text if case_sensitive else text.lower()

    def _parse_aliases(self, value: Any) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        text = str(value).strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass
        separators = ["|", ";", ","]
        for separator in separators:
            if separator in text:
                return [part.strip() for part in text.split(separator) if part.strip()]
        return [text]

    def _optional_string(self, value: Any):
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

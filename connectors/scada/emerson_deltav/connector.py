from __future__ import annotations

import csv
import json
import logging
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.base_connector import BaseConnector
from core.errors import AuthError, ConfigError, ConnectorError, DiscoverError, ReadError

logger = logging.getLogger(__name__)


class EmersonDeltaVConnector(BaseConnector):
    """Emerson DeltaV connector implemented through OPC UA exposure.

    Covered scope:
    - DeltaV systems exposed northbound through OPC UA, either directly or by
      an integration gateway/tunnel bridging the classic DeltaV OPC surface.
    - Current reads and, when the server exposes it, OPC UA historical reads.
    - Optional supplemental CSV/JSON catalogs to help resolve DeltaV tag names,
      aliases or module/parameter labels to OPC UA node ids.

    Explicitly out of scope:
    - Native Windows-only OPC DA/DCOM client implementation.
    - Direct access to DeltaV Continuous Historian / Event Chronicle / Batch
      Historian schemas or proprietary SDKs.
    - DeltaV configuration writes, commands, downloads or acknowledgements.
    """

    connector_id = "emerson_deltav"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 15
    max_retries = 2
    default_port = 4840
    client_factory = None

    def __init__(self) -> None:
        super().__init__()
        self._config: Dict[str, Any] = {}
        self._session_meta: Dict[str, Any] = {}
        self._dry_run = False
        self._tag_catalog: List[Dict[str, Any]] = []
        self._tag_index: Dict[str, Dict[str, Any]] = {}

    def connect(self, config: dict) -> bool:
        start = time.time()
        self.disconnect()
        self._session_meta = {}
        try:
            resolved = self._normalize_config(config)
            self._config = resolved
            self._dry_run = bool(resolved.get("dry_run", False))
            self._tag_catalog, self._tag_index = self._load_tag_catalog(resolved)

            source = self.source(
                host=resolved["endpoint"],
                source_type="scada",
                vendor="emerson",
                extra={
                    "product": resolved.get("product", "DeltaV"),
                    "transport": "opcua",
                    "variant": resolved.get("variant", "deltav_opcua"),
                },
            )

            if self._dry_run:
                self.client = None
                self.connected = True
                self._session_meta = {
                    "mode": "dry_run",
                    "endpoint": resolved["endpoint"],
                    "catalog_records": len(self._tag_catalog),
                    "elapsed_seconds": round(time.time() - start, 3),
                }
                logger.info("DeltaV dry-run connection prepared for %s", resolved["endpoint"])
                return True

            client = self._create_client(resolved)
            (_result, retry_meta) = self.with_retry(lambda: (client.connect() or True))
            self.client = client
            self.connected = True
            self._session_meta = {
                "mode": "live",
                "endpoint": resolved["endpoint"],
                "catalog_records": len(self._tag_catalog),
                "retry": retry_meta,
                "elapsed_seconds": round(time.time() - start, 3),
            }
            logger.info("Connected to DeltaV OPC UA endpoint %s", resolved["endpoint"])
            return True
        except (ConfigError, AuthError) as exc:
            logger.warning("Invalid DeltaV configuration: %s", exc)
        except Exception as exc:
            logger.exception("Failed to connect DeltaV connector")
            self._session_meta = {
                "mode": "live",
                "endpoint": self._config.get("endpoint") or config.get("endpoint") or config.get("host", "unknown"),
                "elapsed_seconds": round(time.time() - start, 3),
                "last_error": str(exc),
            }
        self.connected = False
        return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._config.get("endpoint", "unknown"), source_type="scada", vendor="emerson")
        try:
            effective = self._apply_profile(query)
            operation = str(effective.get("operation", "current")).lower()
            if operation not in {"current", "history"}:
                raise ReadError("operation must be current or history")
            requested = self._resolve_requested_items(effective)
            if not requested:
                raise ReadError("At least one of node_id, node_ids, tag or tags must be provided")

            if effective.get("dry_run", False) or self._dry_run:
                records = self._dry_run_records(requested, operation=operation, query=effective)
                metadata = {
                    "mode": "dry_run",
                    "endpoint": self._config.get("endpoint"),
                    "requested": len(requested),
                    "catalog_records": len(self._tag_catalog),
                    "operation": operation,
                }
                if effective.get("profile"):
                    metadata["profile"] = effective["profile"]
                return self.ok(source, str(effective.get("domain", "raw")), records, metadata, time.time() - start)

            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            records: List[Dict[str, Any]] = []
            errors: List[Dict[str, Any]] = []
            for item in requested:
                try:
                    if operation == "history":
                        records.extend(self._read_history_item(item, effective))
                    else:
                        records.append(self._read_current_item(item))
                except Exception as exc:
                    logger.warning("DeltaV %s read failed for %s: %s", operation, item.get("node_id") or item.get("tag"), exc)
                    errors.append({
                        "node_id": item.get("node_id"),
                        "tag": item.get("tag"),
                        "message": str(exc),
                        "code": getattr(exc, "code", "read_error"),
                    })

            metadata = {
                "mode": "live",
                "endpoint": self._config.get("endpoint"),
                "requested": len(requested),
                "succeeded": len(records),
                "failed": len(errors),
                "transport": "opcua",
                "catalog_records": len(self._tag_catalog),
                "operation": operation,
            }
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            elapsed = time.time() - start
            if records and errors:
                return self.partial(source, str(effective.get("domain", "raw")), records, metadata, elapsed, error={"code": "partial_read", "message": "Some tags/nodes could not be read", "details": {"errors": errors}})
            if errors:
                first = errors[0]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"errors": errors})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except ConnectorError as exc:
            return self.fail(source, str(exc), time.time() - start, code=exc.code, details=getattr(exc, "details", {}))
        except Exception as exc:
            logger.exception("Unexpected DeltaV read failure")
            return self.fail(source, str(exc), time.time() - start, code="exception")

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._config.get("endpoint", "unknown"), source_type="scada", vendor="emerson")
        try:
            if self._dry_run:
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "dry_run",
                        "endpoint": self._config.get("endpoint"),
                        "catalog_records": len(self._tag_catalog),
                    }],
                    {
                        "mode": "dry_run",
                        "transport": "opcua",
                        "catalog_preview": self._tag_catalog[: min(5, len(self._tag_catalog))],
                    },
                    time.time() - start,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")

            namespaces = []
            if hasattr(self.client, "get_namespace_array"):
                namespaces = list(self.client.get_namespace_array() or [])

            root_children = []
            objects_node = self._get_objects_node()
            if objects_node and hasattr(objects_node, "get_children"):
                root_children = list(objects_node.get_children() or [])

            endpoints = []
            if hasattr(self.client, "connect_and_get_server_endpoints"):
                try:
                    endpoints = list(self.client.connect_and_get_server_endpoints() or [])
                except Exception:
                    logger.debug("DeltaV endpoint introspection failed", exc_info=True)

            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "endpoint": self._config.get("endpoint"),
                    "namespace_count": len(namespaces),
                    "objects_children": len(root_children),
                    "catalog_records": len(self._tag_catalog),
                    "endpoint_descriptions": len(endpoints),
                }],
                {
                    "mode": "live",
                    "transport": "opcua",
                    "namespaces": namespaces[:10],
                    "session": self._session_meta,
                },
                time.time() - start,
            )
        except Exception as exc:
            logger.exception("DeltaV test failed")
            return self.fail(source, str(exc), time.time() - start, code="test_failed")

    def discover(self) -> list:
        source = self._last_source or self.source(host=self._config.get("endpoint", "unknown"), source_type="scada", vendor="emerson")
        items: List[Dict[str, Any]] = [
            {
                "type": "notes",
                "source": source,
                "server": "Emerson DeltaV",
                "transport": "OPC UA",
                "relation": [
                    "This connector targets DeltaV exposed northbound through an OPC UA-capable layer, either direct or via gateway/tunnel from the classic DeltaV OPC surface.",
                    "Native OPC DA/DCOM and direct historian database integrations are intentionally not implemented in this Python/Linux runtime.",
                    "Optional CSV/JSON tag catalogs can be loaded to improve discovery and tag-to-node mapping without replacing the live OPC UA data path.",
                ],
            }
        ]

        if self._tag_catalog:
            items.append({
                "type": "catalog_preview",
                "source": source,
                "count": len(self._tag_catalog),
                "items": self._tag_catalog[: int(self._config.get("catalog_preview_limit", 50))],
            })

        if self._dry_run:
            if not self._tag_catalog:
                items.append({
                    "type": "browse_preview",
                    "source": source,
                    "items": [
                        {"node_id": "ns=2;s=Area1/UnitA/PIC-101/PV.CV", "browse_name": "PIC-101/PV.CV", "display_name": "PIC-101 PV", "path": ["Objects", "Area1", "UnitA", "PIC-101", "PV.CV"], "children_count": 0, "mode": "dry_run"},
                        {"node_id": "ns=2;s=Area1/UnitA/FIC-102/OUT.CV", "browse_name": "FIC-102/OUT.CV", "display_name": "FIC-102 OUT", "path": ["Objects", "Area1", "UnitA", "FIC-102", "OUT.CV"], "children_count": 0, "mode": "dry_run"},
                    ],
                })
            return items

        if not self.connected or not self.client:
            return items

        try:
            max_depth = int(self._config.get("discover_max_depth", 2))
            max_nodes = int(self._config.get("discover_max_nodes", 50))
            objects = self._get_objects_node()
            if not objects:
                return items
            browsed: List[Dict[str, Any]] = []
            self._browse_node(objects, depth=0, max_depth=max_depth, max_nodes=max_nodes, path=["Objects"], sink=browsed)
            items.append({
                "type": "browse_preview",
                "source": source,
                "items": browsed,
                "metadata": {
                    "discover_max_depth": max_depth,
                    "discover_max_nodes": max_nodes,
                    "count": len(browsed),
                },
            })
            return items
        except Exception as exc:
            logger.exception("DeltaV discover failed")
            raise DiscoverError(str(exc))

    def disconnect(self) -> None:
        client = getattr(self, "client", None)
        if client and hasattr(client, "disconnect"):
            try:
                client.disconnect()
            except Exception:
                logger.debug("Ignoring disconnect failure for DeltaV client", exc_info=True)
        super().disconnect()

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        from core.auth_manager import AuthManager

        resolved = AuthManager.resolve_config(config)
        endpoint = (resolved.get("endpoint") or "").strip()
        host = (resolved.get("host") or "").strip()
        port = int(resolved.get("port") or self.default_port)
        if not endpoint:
            if not host:
                raise ConfigError("host or endpoint is required")
            endpoint = f"opc.tcp://{host}:{port}"
        if not endpoint.startswith(("opc.tcp://", "http://", "https://")):
            raise ConfigError("endpoint must start with opc.tcp://, http:// or https://")
        resolved["endpoint"] = endpoint
        resolved["host"] = host or endpoint
        resolved.setdefault("port", port)
        resolved.setdefault("variant", "deltav_opcua")
        resolved.setdefault("product", "Emerson DeltaV")
        resolved.setdefault("security_mode", "none")
        resolved.setdefault("security_policy", "None")
        resolved.setdefault("application_name", "trim-connectors-emerson-deltav")
        resolved.setdefault("discover_max_depth", 2)
        resolved.setdefault("discover_max_nodes", 50)
        resolved.setdefault("read_max_nodes", 25)
        resolved.setdefault("history_max_values", 500)
        resolved.setdefault("catalog_preview_limit", 50)
        resolved.setdefault("catalog_case_sensitive", False)
        resolved.setdefault("catalog_delimiter", ",")
        resolved.setdefault("catalog_format", "auto")
        self._validate_config(resolved)
        return resolved

    def _validate_config(self, config: Dict[str, Any]) -> None:
        max_nodes = int(config.get("read_max_nodes", 25))
        if max_nodes < 1 or max_nodes > 500:
            raise ConfigError("read_max_nodes must be between 1 and 500")
        history_max_values = int(config.get("history_max_values", 500))
        if history_max_values < 1 or history_max_values > 5000:
            raise ConfigError("history_max_values must be between 1 and 5000")
        discover_max_nodes = int(config.get("discover_max_nodes", 50))
        if discover_max_nodes < 1 or discover_max_nodes > 1000:
            raise ConfigError("discover_max_nodes must be between 1 and 1000")
        security_mode = str(config.get("security_mode", "none")).lower()
        if security_mode not in {"none", "sign", "signandencrypt", "sign_and_encrypt"}:
            raise ConfigError("security_mode must be one of: none, sign, signAndEncrypt")
        if security_mode != "none" and (not config.get("certificate") or not config.get("private_key")):
            raise ConfigError("certificate and private_key are required when security_mode is enabled")
        catalog_path = config.get("tag_catalog_path") or config.get("dictionary_path")
        if catalog_path:
            if not Path(str(catalog_path)).exists():
                raise ConfigError(f"tag catalog file not found: {catalog_path}")
        catalog_format = str(config.get("catalog_format", "auto")).lower()
        if catalog_format not in {"auto", "csv", "json"}:
            raise ConfigError("catalog_format must be auto, csv or json")

    def _create_client(self, config: Dict[str, Any]):
        factory = self.client_factory
        if factory is None:
            try:
                from asyncua.sync import Client  # type: ignore
            except ImportError as exc:
                raise ConfigError("asyncua is required for live DeltaV OPC UA connections") from exc
            factory = Client
        client = factory(url=config["endpoint"], timeout=self.timeout_seconds)
        if hasattr(client, "application_uri"):
            try:
                client.application_uri = config.get("application_name")
            except Exception:
                logger.debug("Could not set application_uri on OPC UA client", exc_info=True)
        if config.get("username") and hasattr(client, "set_user"):
            client.set_user(config["username"])
        if config.get("password") and hasattr(client, "set_password"):
            client.set_password(config["password"])
        self._apply_security(client, config)
        return client

    def _apply_security(self, client: Any, config: Dict[str, Any]) -> None:
        security_mode = str(config.get("security_mode", "none")).lower()
        if security_mode == "none":
            return
        security_policy = str(config.get("security_policy", "Basic256Sha256"))
        certificate = config.get("certificate")
        private_key = config.get("private_key")
        server_certificate = config.get("server_certificate")
        security_string = f"{security_policy},{security_mode},{certificate},{private_key}"
        if server_certificate:
            security_string = f"{security_string},{server_certificate}"
        if hasattr(client, "set_security_string"):
            client.set_security_string(security_string)

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profiles = self._parse_profiles(self._config.get("profiles"))
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        return merged

    def _parse_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be a mapping or JSON object string") from exc
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed_keys = {"node_id", "node_ids", "tag", "tags", "domain", "dry_run", "operation", "start_time", "end_time", "num_values", "include_bounds"}
        profiles: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed_keys)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            profiles[str(name)] = dict(profile)
        return profiles

    def _resolve_requested_items(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        if query.get("node_id"):
            items.append(self._resolve_item(node_id=str(query["node_id"])))
        if isinstance(query.get("node_ids"), list):
            for value in query["node_ids"]:
                if value:
                    items.append(self._resolve_item(node_id=str(value)))
        if query.get("tag"):
            items.append(self._resolve_item(tag=str(query["tag"])))
        if isinstance(query.get("tags"), list):
            for value in query["tags"]:
                if value:
                    items.append(self._resolve_item(tag=str(value)))

        unique: List[Dict[str, Any]] = []
        seen = set()
        for item in items:
            key = item.get("node_id") or f"tag:{item.get('tag')}"
            if key not in seen:
                unique.append(item)
                seen.add(key)

        max_nodes = int(query.get("max_nodes") or self._config.get("read_max_nodes", 25))
        if len(unique) > max_nodes:
            raise ReadError(f"Requested {len(unique)} nodes/tags, above configured max of {max_nodes}")
        return unique

    def _resolve_item(self, *, node_id: Optional[str] = None, tag: Optional[str] = None) -> Dict[str, Any]:
        if node_id:
            entry = self._lookup_catalog_by_node_id(node_id)
            item = {"node_id": node_id}
            if entry:
                item.update({
                    "tag": entry.get("tag") or entry.get("name"),
                    "description": entry.get("description"),
                    "area": entry.get("area"),
                    "module": entry.get("module"),
                    "parameter": entry.get("parameter"),
                    "unit": entry.get("unit"),
                })
            return item
        if not tag:
            raise ConfigError("tag or node_id is required")
        entry = self._lookup_catalog_by_tag(tag)
        if entry:
            return {
                "tag": entry.get("tag") or tag,
                "node_id": entry.get("node_id") or entry.get("item") or entry.get("opc_item_path") or entry.get("opc_path") or tag,
                "description": entry.get("description"),
                "area": entry.get("area"),
                "module": entry.get("module"),
                "parameter": entry.get("parameter"),
                "unit": entry.get("unit"),
            }
        return {"tag": tag, "node_id": tag}

    def _read_current_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        node_id = item.get("node_id")
        if not node_id:
            raise ReadError("Resolved item is missing node_id")
        node = self.client.get_node(node_id)
        data_value = node.get_data_value() if hasattr(node, "get_data_value") else None
        value = data_value.Value.Value if data_value and getattr(data_value, "Value", None) is not None and hasattr(data_value.Value, "Value") else node.read_value()
        status_code = None
        source_ts = None
        server_ts = None
        if data_value is not None:
            status = getattr(data_value, "StatusCode", None)
            status_code = str(status) if status is not None else None
            source_ts = self._serialize_scalar(getattr(data_value, "SourceTimestamp", None))
            server_ts = self._serialize_scalar(getattr(data_value, "ServerTimestamp", None))
        browse_name = self._safe_read_browse_name(node)
        display_name = self._safe_read_display_name(node)
        return {
            "tag": item.get("tag") or browse_name or node_id,
            "node_id": node_id,
            "browse_name": browse_name,
            "display_name": display_name,
            "description": item.get("description"),
            "area": item.get("area"),
            "module": item.get("module"),
            "parameter": item.get("parameter"),
            "unit": item.get("unit"),
            "value": self._serialize_value(value),
            "status_code": status_code,
            "source_timestamp": source_ts,
            "server_timestamp": server_ts,
        }

    def _read_history_item(self, item: Dict[str, Any], query: Dict[str, Any]) -> List[Dict[str, Any]]:
        node_id = item.get("node_id")
        if not node_id:
            raise ReadError("Resolved item is missing node_id")
        node = self.client.get_node(node_id)
        if not hasattr(node, "read_raw_history"):
            raise ReadError("Target OPC UA server/client does not expose read_raw_history")
        start_time = self._parse_datetime(query.get("start_time"))
        end_time = self._parse_datetime(query.get("end_time"))
        num_values = int(query.get("num_values") or 0)
        include_bounds = bool(query.get("include_bounds", False))
        history_cap = int(self._config.get("history_max_values", 500))
        if num_values < 0:
            raise ReadError("num_values must be >= 0")
        if num_values > history_cap:
            raise ReadError(f"Requested num_values {num_values} exceeds configured history_max_values {history_cap}")

        history_values = self._invoke_history_read(node, start_time=start_time, end_time=end_time, num_values=num_values, include_bounds=include_bounds)
        records: List[Dict[str, Any]] = []
        for sample in list(history_values or []):
            data_value = self._unwrap_history_value(sample)
            if data_value is None:
                continue
            value = None
            if getattr(data_value, "Value", None) is not None and hasattr(data_value.Value, "Value"):
                value = data_value.Value.Value
            status = getattr(data_value, "StatusCode", None)
            records.append({
                "tag": item.get("tag") or node_id,
                "node_id": node_id,
                "description": item.get("description"),
                "area": item.get("area"),
                "module": item.get("module"),
                "parameter": item.get("parameter"),
                "unit": item.get("unit"),
                "value": self._serialize_value(value),
                "status_code": str(status) if status is not None else None,
                "source_timestamp": self._serialize_scalar(getattr(data_value, "SourceTimestamp", None)),
                "server_timestamp": self._serialize_scalar(getattr(data_value, "ServerTimestamp", None)),
                "operation": "history",
            })
        return records

    def _invoke_history_read(self, node: Any, *, start_time: Optional[datetime], end_time: Optional[datetime], num_values: int, include_bounds: bool):
        try:
            return node.read_raw_history(starttime=start_time, endtime=end_time, numvalues=num_values, return_bounds=include_bounds)
        except TypeError:
            pass
        try:
            return node.read_raw_history(start_time, end_time, num_values, include_bounds)
        except TypeError:
            pass
        try:
            return node.read_raw_history(start_time, end_time, num_values)
        except TypeError as exc:
            raise ReadError("Unable to invoke read_raw_history with installed OPC UA client API") from exc

    def _unwrap_history_value(self, sample: Any):
        if sample is None:
            return None
        for attr in ("DataValue", "Value"):
            inner = getattr(sample, attr, None)
            if inner is not None and hasattr(inner, "SourceTimestamp"):
                return inner
        return sample if hasattr(sample, "SourceTimestamp") or hasattr(sample, "ServerTimestamp") else None

    def _load_tag_catalog(self, config: Dict[str, Any]) -> tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        path_value = config.get("tag_catalog_path") or config.get("dictionary_path")
        if not path_value:
            return [], {}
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
        rows = [row for row in rows if row.get("tag") or row.get("node_id")]
        index: Dict[str, Dict[str, Any]] = {}
        case_sensitive = bool(config.get("catalog_case_sensitive", False))
        for row in rows:
            for key in [row.get("tag"), row.get("node_id")]:
                if not key:
                    continue
                normalized_key = key if case_sensitive else key.lower()
                index.setdefault(normalized_key, row)
        return rows, index

    def _normalize_catalog_record(self, row: Dict[str, Any]) -> Dict[str, Any]:
        normalized = {str(k).strip(): self._stringify(v) for k, v in row.items()}
        tag = normalized.get("tag") or normalized.get("name") or normalized.get("tagname") or normalized.get("parameter_path") or normalized.get("alias")
        node_id = normalized.get("node_id") or normalized.get("opc_item_path") or normalized.get("opc_path") or normalized.get("item") or normalized.get("item_id")
        module = normalized.get("module") or normalized.get("module_name") or normalized.get("modulepath")
        parameter = normalized.get("parameter") or normalized.get("parameter_name") or normalized.get("attribute")
        return {
            "tag": tag,
            "node_id": node_id,
            "description": normalized.get("description") or normalized.get("comment"),
            "area": normalized.get("area") or normalized.get("plant_area") or normalized.get("group"),
            "module": module,
            "parameter": parameter,
            "unit": normalized.get("unit") or normalized.get("eu") or normalized.get("engineering_unit"),
            "raw": normalized,
        }

    def _lookup_catalog_by_tag(self, tag: str) -> Optional[Dict[str, Any]]:
        if not tag:
            return None
        key = tag if self._config.get("catalog_case_sensitive", False) else tag.lower()
        return self._tag_index.get(key)

    def _lookup_catalog_by_node_id(self, node_id: str) -> Optional[Dict[str, Any]]:
        if not node_id:
            return None
        key = node_id if self._config.get("catalog_case_sensitive", False) else node_id.lower()
        return self._tag_index.get(key)

    def _get_objects_node(self):
        if hasattr(self.client, "nodes") and getattr(self.client.nodes, "objects", None) is not None:
            return self.client.nodes.objects
        if hasattr(self.client, "get_objects_node"):
            return self.client.get_objects_node()
        return None

    def _browse_node(self, node: Any, *, depth: int, max_depth: int, max_nodes: int, path: List[str], sink: List[Dict[str, Any]]) -> None:
        if depth >= max_depth or len(sink) >= max_nodes:
            return
        children = list(node.get_children() or []) if hasattr(node, "get_children") else []
        for child in children:
            if len(sink) >= max_nodes:
                return
            browse_name = self._safe_read_browse_name(child)
            display_name = self._safe_read_display_name(child)
            child_path = [*path, browse_name or display_name or "node"]
            entry = {
                "node_id": self._safe_node_id(child),
                "browse_name": browse_name,
                "display_name": display_name,
                "path": child_path,
                "children_count": self._safe_children_count(child),
                "node_class": self._safe_node_class(child),
            }
            sink.append(entry)
            self._browse_node(child, depth=depth + 1, max_depth=max_depth, max_nodes=max_nodes, path=child_path, sink=sink)

    def _safe_node_id(self, node: Any) -> str:
        node_id = getattr(node, "nodeid", None)
        if node_id is None:
            return "unknown"
        if hasattr(node_id, "to_string"):
            return str(node_id.to_string())
        return str(node_id)

    def _safe_read_browse_name(self, node: Any) -> Optional[str]:
        try:
            browse = node.read_browse_name() if hasattr(node, "read_browse_name") else None
            if browse is None:
                return None
            return getattr(browse, "Name", None) or str(browse)
        except Exception:
            return None

    def _safe_read_display_name(self, node: Any) -> Optional[str]:
        try:
            display = node.read_display_name() if hasattr(node, "read_display_name") else None
            if display is None:
                return None
            return getattr(display, "Text", None) or str(display)
        except Exception:
            return None

    def _safe_children_count(self, node: Any) -> int:
        try:
            return len(list(node.get_children() or [])) if hasattr(node, "get_children") else 0
        except Exception:
            return 0

    def _safe_node_class(self, node: Any) -> Optional[str]:
        try:
            value = node.read_node_class() if hasattr(node, "read_node_class") else None
            return str(value) if value is not None else None
        except Exception:
            return None

    def _dry_run_records(self, items: List[Dict[str, Any]], *, operation: str, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        if operation == "history":
            result: List[Dict[str, Any]] = []
            for item_index, item in enumerate(items, start=1):
                for sample_index in range(3):
                    ts = now.replace(microsecond=0)
                    ts = ts if sample_index == 0 else ts.replace(second=min(59, sample_index * 10))
                    result.append({
                        "tag": item.get("tag") or item.get("node_id"),
                        "node_id": item.get("node_id"),
                        "description": item.get("description"),
                        "area": item.get("area"),
                        "module": item.get("module"),
                        "parameter": item.get("parameter"),
                        "unit": item.get("unit"),
                        "value": item_index * 10 + sample_index,
                        "status_code": "Good",
                        "source_timestamp": ts.isoformat(),
                        "server_timestamp": ts.isoformat(),
                        "operation": "history",
                    })
            return result
        return [self._dry_run_record(item, index=index + 1) for index, item in enumerate(items)]

    def _dry_run_record(self, item: Dict[str, Any], *, index: int) -> Dict[str, Any]:
        return {
            "tag": item.get("tag") or item.get("node_id"),
            "node_id": item.get("node_id"),
            "browse_name": (item.get("tag") or item.get("node_id") or "tag").split(".")[-1],
            "display_name": item.get("tag") or item.get("node_id"),
            "description": item.get("description"),
            "area": item.get("area"),
            "module": item.get("module"),
            "parameter": item.get("parameter"),
            "unit": item.get("unit"),
            "value": index,
            "status_code": "Good",
            "source_timestamp": self.now_iso(),
            "server_timestamp": self.now_iso(),
            "operation": "current",
        }

    def _parse_datetime(self, value: Any) -> Optional[datetime]:
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return value
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError as exc:
            raise ReadError(f"Invalid datetime value: {value}") from exc

    def _serialize_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {str(k): self._serialize_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self._serialize_value(v) for v in value]
        return self._serialize_scalar(value)

    def _serialize_scalar(self, value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    def _stringify(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from core.base_connector import BaseConnector
from core.errors import ConfigError, ConnectorError, DiscoverError, ReadError

logger = logging.getLogger(__name__)


class SiemensWinccConnector(BaseConnector):
    """Siemens WinCC connector implemented through northbound OPC UA exposure.

    Covered scope:
    - WinCC Unified / Professional / PC Runtime when an OPC UA endpoint is exposed
    - Tag reads, connection tests, advisory preflight, and namespace discovery via OPC UA

    Explicitly out of scope:
    - Native WinCC OA APIs
    - Direct proprietary historian/archive access
    - JavaScript/VBS runtime APIs inside WinCC projects
    - Any write/command operation
    """

    connector_id = "siemens_wincc"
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

    def connect(self, config: dict) -> bool:
        start = time.time()
        self.disconnect()
        self._session_meta = {}
        try:
            resolved = self._normalize_config(config)
            self._config = resolved
            self._dry_run = bool(resolved.get("dry_run", False))
            self.retry_policy.max_retries = int(resolved.get("max_retries", self.max_retries))
            self.retry_policy.total_time_budget_seconds = float(
                resolved.get("retry_total_time_budget_seconds", max(float(self.timeout_seconds), float(resolved.get("timeout_seconds", self.timeout_seconds))))
            )
            source = self.source(
                host=resolved["endpoint"],
                source_type="scada",
                vendor="siemens",
                extra={
                    "product": resolved.get("product", "SIMATIC WinCC"),
                    "family": resolved.get("family", "wincc"),
                    "transport": "opcua",
                    "variant": resolved.get("variant", "wincc_opcua"),
                },
            )
            if self._dry_run:
                self.client = None
                self.connected = True
                self._session_meta = {
                    "mode": "dry_run",
                    "endpoint": resolved["endpoint"],
                    "preflight_summary": self._build_runtime_preflight(mode="dry_run"),
                    "elapsed_seconds": round(time.time() - start, 3),
                }
                logger.info("WinCC dry-run connection prepared for %s", resolved["endpoint"])
                return True

            client = self._create_client(resolved)
            (_result, retry_meta) = self.with_retry(lambda: (client.connect() or True))
            self.client = client
            self.connected = True
            preflight_summary = self._build_runtime_preflight(mode="live") if resolved.get("preflight_on_connect", True) else {
                "mode": "live",
                "executed": False,
                "reason": "disabled",
            }
            self._session_meta = {
                "mode": "live",
                "endpoint": resolved["endpoint"],
                "retry": retry_meta,
                "preflight_summary": preflight_summary,
                "elapsed_seconds": round(time.time() - start, 3),
            }
            logger.info("Connected to WinCC OPC UA endpoint %s", resolved["endpoint"])
            return True
        except ConfigError as exc:
            logger.warning("Invalid Siemens WinCC configuration: %s", exc)
            self._session_meta = {
                "mode": "config_error",
                "endpoint": (config or {}).get("endpoint") or (config or {}).get("host"),
                "last_error": str(exc),
                "elapsed_seconds": round(time.time() - start, 3),
            }
        except Exception as exc:
            logger.exception("Failed to connect Siemens WinCC connector")
            self._session_meta = {
                "mode": "live",
                "endpoint": self._config.get("endpoint") or config.get("endpoint") or config.get("host", "unknown"),
                "elapsed_seconds": round(time.time() - start, 3),
                "last_error": str(exc),
            }
        self.connected = False
        self.client = None
        self._config = {}
        return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(
            host=self._config.get("endpoint", "unknown"),
            source_type="scada",
            vendor="siemens",
            extra={"product": "SIMATIC WinCC", "transport": "opcua"},
        )
        try:
            effective_query = self._apply_profile(query)
            node_ids = self._resolve_node_ids(effective_query)
            domain = str(effective_query.get("domain", "raw"))
            if effective_query.get("dry_run", False) or self._dry_run:
                records = [self._dry_run_record(node_id=node_id, value=index + 1) for index, node_id in enumerate(node_ids)]
                metadata = self._build_read_metadata(effective_query, len(node_ids), len(records), 0)
                metadata.update({
                    "mode": "dry_run",
                    "read_count": len(records),
                })
                return self.ok(source, domain, records, metadata, time.time() - start)

            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            records: List[Dict[str, Any]] = []
            errors: List[Dict[str, Any]] = []
            for node_id in node_ids:
                try:
                    records.append(self._read_node(node_id))
                except Exception as exc:
                    logger.warning("WinCC read failed for %s: %s", node_id, exc)
                    errors.append({
                        "node_id": node_id,
                        "message": str(exc),
                        "code": getattr(exc, "code", "read_error"),
                        "exception_type": exc.__class__.__name__,
                    })

            metadata = self._build_read_metadata(effective_query, len(node_ids), len(records), len(errors))
            elapsed = time.time() - start
            if records and errors:
                return self.partial(
                    source,
                    domain,
                    records,
                    metadata,
                    elapsed,
                    error={
                        "code": "partial_read",
                        "message": "Some WinCC nodes could not be read",
                        "details": {"errors": errors},
                    },
                )
            if errors:
                first = errors[0]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"errors": errors})
            return self.ok(source, domain, records, metadata, elapsed)
        except ConnectorError as exc:
            return self.fail(source, str(exc), time.time() - start, code=exc.code, details=getattr(exc, "details", {}))
        except Exception as exc:
            logger.exception("Unexpected WinCC read failure")
            return self.fail(source, str(exc), time.time() - start, code="exception", details={"exception_type": exc.__class__.__name__})

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(
            host=self._config.get("endpoint", "unknown"),
            source_type="scada",
            vendor="siemens",
            extra={"product": "SIMATIC WinCC", "transport": "opcua"},
        )
        try:
            if self._dry_run:
                preflight_summary = self._session_meta.get("preflight_summary") or self._build_runtime_preflight(mode="dry_run")
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "endpoint": self._config.get("endpoint"),
                        "transport": "opc.tcp",
                        "variant": self._config.get("variant", "wincc_opcua"),
                        "family": self._config.get("family", "wincc"),
                    }],
                    {
                        "mode": "dry_run",
                        "transport": "opcua",
                        "coverage": self._coverage_summary(),
                        "preflight_summary": preflight_summary,
                        "session": self._session_meta,
                    },
                    time.time() - start,
                )
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")

            preflight_summary = self._build_runtime_preflight(mode="live")
            self._session_meta["preflight_summary"] = preflight_summary
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "endpoint": self._config.get("endpoint"),
                    "transport": "opc.tcp",
                    "variant": self._config.get("variant", "wincc_opcua"),
                    "family": self._config.get("family", "wincc"),
                    "namespace_count": preflight_summary.get("namespace_count", 0),
                    "endpoint_count": preflight_summary.get("endpoint_count", 0),
                    "objects_children": preflight_summary.get("objects_children", 0),
                }],
                {
                    "mode": "live",
                    "transport": "opcua",
                    "coverage": self._coverage_summary(),
                    "preflight_summary": preflight_summary,
                    "session": self._session_meta,
                },
                time.time() - start,
            )
        except Exception as exc:
            logger.exception("WinCC test failed")
            return self.fail(source, str(exc), time.time() - start, code="test_failed", details={"exception_type": exc.__class__.__name__})

    def discover(self) -> list:
        source = self._last_source or self.source(
            host=self._config.get("endpoint", "unknown"),
            source_type="scada",
            vendor="siemens",
            extra={"product": "SIMATIC WinCC", "transport": "opcua"},
        )
        notes = {
            "type": "notes",
            "source": source,
            "transport": "OPC UA",
            "coverage": self._coverage_summary(),
            "relation": [
                "This connector intentionally covers Siemens WinCC through a northbound OPC UA endpoint exposed by WinCC or an associated Siemens integration layer.",
                "It does not pretend to cover WinCC OA native APIs, internal scripting runtimes, or proprietary archives/historian surfaces.",
                "Discovery is bounded and runtime-facing: useful for validating namespace shape, browse roots and tag/node candidates before real site validation.",
            ],
        }
        root_node_ids = list(self._config.get("browse_root_node_ids") or ["i=85"])
        max_depth = int(self._config.get("discover_max_depth", 2))
        max_nodes = int(self._config.get("discover_max_nodes", 50))

        if self._dry_run:
            return [
                notes,
                {
                    "type": "browse_preview",
                    "source": source,
                    "items": [
                        {"node_id": "i=85", "browse_name": "Objects", "display_name": "Objects", "node_class": "Object", "depth": 0, "parent_node_id": None},
                        {"node_id": "ns=3;s=Demo.Folder", "browse_name": "Demo.Folder", "display_name": "Demo Folder", "node_class": "Object", "depth": 1, "parent_node_id": "i=85"},
                        {"node_id": "ns=3;s=Demo.Tag1", "browse_name": "Demo.Tag1", "display_name": "Demo Tag 1", "node_class": "Variable", "depth": 2, "parent_node_id": "ns=3;s=Demo.Folder"},
                    ],
                    "metadata": {
                        "mode": "dry_run",
                        "root_node_ids": root_node_ids,
                        "discover_max_depth": max_depth,
                        "discover_max_nodes": max_nodes,
                        "preflight_summary": self._session_meta.get("preflight_summary") or self._build_runtime_preflight(mode="dry_run"),
                    },
                },
            ]
        if not self.connected or not self.client:
            return [notes, {"type": "browse_preview", "source": source, "items": [], "metadata": {"mode": "offline", "root_node_ids": root_node_ids, "discover_max_depth": max_depth, "discover_max_nodes": max_nodes}}]
        try:
            objects = self._get_objects_node()
            if not objects:
                return [notes, {"type": "browse_preview", "source": source, "items": [], "metadata": {"mode": "live", "root_node_ids": root_node_ids, "discover_max_depth": max_depth, "discover_max_nodes": max_nodes, "count": 0}}]
            discovered: List[Dict[str, Any]] = []
            self._browse_node(objects, depth=0, max_depth=max_depth, max_nodes=max_nodes, path=["Objects"], sink=discovered, parent_node_id=None)
            return [
                notes,
                {
                    "type": "browse_preview",
                    "source": source,
                    "items": discovered,
                    "metadata": {
                        "mode": "live",
                        "root_node_ids": root_node_ids,
                        "discover_max_depth": max_depth,
                        "discover_max_nodes": max_nodes,
                        "count": len(discovered),
                        "preflight_summary": self._session_meta.get("preflight_summary") or self._build_runtime_preflight(mode="live"),
                    },
                },
            ]
        except Exception as exc:
            logger.exception("WinCC discover failed")
            raise DiscoverError(str(exc), details={"exception_type": exc.__class__.__name__})

    def disconnect(self) -> None:
        client = getattr(self, "client", None)
        if client and hasattr(client, "disconnect"):
            try:
                client.disconnect()
            except Exception:
                logger.debug("Ignoring disconnect failure for Siemens WinCC client", exc_info=True)
        self._config = {}
        self._dry_run = False
        super().disconnect()

    def _normalize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        from core.auth_manager import AuthManager

        resolved = AuthManager.resolve_config(config)
        alias_pairs = {
            "certificate_path": "certificate",
            "private_key_path": "private_key",
            "client_certificate_path": "certificate",
            "client_private_key_path": "private_key",
            "wincc_endpoint": "endpoint",
            "wincc_host": "host",
            "wincc_port": "port",
        }
        for source_key, target_key in alias_pairs.items():
            if resolved.get(target_key) in (None, "") and resolved.get(source_key) not in (None, ""):
                resolved[target_key] = resolved[source_key]

        endpoint = (resolved.get("endpoint") or "").strip()
        host = (resolved.get("host") or "").strip()
        port = int(resolved.get("port") or self.default_port)
        if not endpoint:
            if not host:
                raise ConfigError("host or endpoint is required")
            endpoint = f"opc.tcp://{host}:{port}"
        if not endpoint.startswith(("opc.tcp://", "https://", "http://")):
            raise ConfigError("endpoint must start with opc.tcp://, http:// or https://")
        resolved["endpoint"] = endpoint.rstrip("/")
        resolved["host"] = host or self._host_from_endpoint(endpoint)
        AuthManager.validate_minimum_fields(self.auth_type, resolved)
        resolved.setdefault("port", port)
        resolved.setdefault("family", "wincc")
        resolved.setdefault("variant", "wincc_opcua")
        resolved.setdefault("product", "SIMATIC WinCC")
        resolved.setdefault("security_mode", "none")
        resolved.setdefault("security_policy", "None")
        resolved.setdefault("application_name", "trim-connectors-siemens-wincc")
        resolved.setdefault("discover_max_depth", 2)
        resolved.setdefault("discover_max_nodes", 50)
        resolved.setdefault("read_max_nodes", 25)
        resolved.setdefault("browse_root_node_ids", ["i=85"])
        resolved.setdefault("preflight_on_connect", True)
        resolved.setdefault("profiles", self._validate_profiles(resolved.get("profiles")))
        resolved["timeout_seconds"] = float(resolved.get("timeout_seconds", self.timeout_seconds))
        resolved.setdefault("max_retries", self.max_retries)
        resolved.setdefault("retry_total_time_budget_seconds", max(float(self.timeout_seconds), float(resolved["timeout_seconds"])))
        self._validate_security_config(resolved)
        return resolved

    def _validate_security_config(self, config: Dict[str, Any]) -> None:
        max_nodes = int(config.get("read_max_nodes", 25))
        if max_nodes < 1 or max_nodes > 500:
            raise ConfigError("read_max_nodes must be between 1 and 500")
        discover_max_nodes = int(config.get("discover_max_nodes", 50))
        if discover_max_nodes < 1 or discover_max_nodes > 1000:
            raise ConfigError("discover_max_nodes must be between 1 and 1000")
        security_mode = str(config.get("security_mode", "none")).lower().replace("_", "")
        if security_mode not in {"none", "sign", "signandencrypt"}:
            raise ConfigError("security_mode must be one of: none, sign, signAndEncrypt")
        if security_mode != "none" and (not config.get("certificate") or not config.get("private_key")):
            raise ConfigError("certificate and private_key are required when security_mode is enabled")

    def _create_client(self, config: Dict[str, Any]):
        factory = self.client_factory
        if factory is None:
            try:
                from asyncua.sync import Client  # type: ignore
            except ImportError as exc:
                raise ConfigError("asyncua is required for live Siemens WinCC OPC UA connections") from exc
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
        security_mode = str(config.get("security_mode", "none")).lower().replace("_", "")
        if security_mode == "none":
            return
        security_policy = str(config.get("security_policy", "Basic256Sha256"))
        certificate = config.get("certificate")
        private_key = config.get("private_key")
        security_string = f"{security_policy},{'SignAndEncrypt' if security_mode == 'signandencrypt' else 'Sign'},{certificate},{private_key}"
        if hasattr(client, "set_security_string"):
            client.set_security_string(security_string)

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profiles = self._config.get("profiles", {})
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        return merged

    def _resolve_node_ids(self, query: Dict[str, Any]) -> List[str]:
        node_ids: List[str] = []
        if query.get("node_id") not in (None, ""):
            node_ids.append(str(query["node_id"]))
        if query.get("tag") not in (None, ""):
            node_ids.append(str(query["tag"]))
        multi_value = query.get("node_ids") or query.get("tags")
        if isinstance(multi_value, str):
            try:
                parsed = json.loads(multi_value)
                multi_value = parsed if isinstance(parsed, list) else [multi_value]
            except json.JSONDecodeError:
                multi_value = [part.strip() for part in multi_value.split(",") if part.strip()]
        if isinstance(multi_value, list):
            node_ids.extend(str(item) for item in multi_value if str(item).strip())
        unique: List[str] = []
        seen = set()
        for item in node_ids:
            if item not in seen:
                unique.append(item)
                seen.add(item)
        if not unique:
            raise ReadError("Provide node_id, tag, node_ids or tags")
        max_nodes = int(query.get("max_nodes") or self._config.get("read_max_nodes", 25))
        if len(unique) > max_nodes:
            raise ReadError(f"Requested {len(unique)} nodes, above configured max of {max_nodes}")
        return unique

    def _read_node(self, node_id: str) -> Dict[str, Any]:
        node = self.client.get_node(node_id)
        data_value = node.get_data_value() if hasattr(node, "get_data_value") else node.read_data_value() if hasattr(node, "read_data_value") else None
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
        normalized_value = self._serialize_value(value)
        return {
            "node_id": node_id,
            "browse_name": browse_name,
            "display_name": display_name,
            "value": normalized_value,
            "value_type": self._infer_value_type(normalized_value),
            "quality": self._quality_from_status(status_code),
            "status_code": status_code,
            "source_timestamp": source_ts,
            "server_timestamp": server_ts,
        }

    def _get_objects_node(self):
        if hasattr(self.client, "nodes") and getattr(self.client.nodes, "objects", None) is not None:
            return self.client.nodes.objects
        if hasattr(self.client, "get_objects_node"):
            return self.client.get_objects_node()
        if hasattr(self.client, "get_node"):
            try:
                return self.client.get_node("i=85")
            except Exception:
                return None
        return None

    def _browse_node(self, node: Any, *, depth: int, max_depth: int, max_nodes: int, path: List[str], sink: List[Dict[str, Any]], parent_node_id: Optional[str]) -> None:
        node_id = self._safe_node_id(node)
        sink.append({
            "node_id": node_id,
            "browse_name": self._safe_read_browse_name(node),
            "display_name": self._safe_read_display_name(node),
            "path": path,
            "children_count": self._safe_children_count(node),
            "node_class": self._safe_node_class(node),
            "depth": depth,
            "parent_node_id": parent_node_id,
        })
        if depth >= max_depth or len(sink) >= max_nodes:
            return
        children = list(node.get_children() or []) if hasattr(node, "get_children") else []
        for child in children:
            if len(sink) >= max_nodes:
                return
            browse_name = self._safe_read_browse_name(child)
            display_name = self._safe_read_display_name(child)
            child_label = browse_name or display_name or "node"
            child_path = [*path, child_label]
            self._browse_node(child, depth=depth + 1, max_depth=max_depth, max_nodes=max_nodes, path=child_path, sink=sink, parent_node_id=node_id)

    def _build_runtime_preflight(self, mode: str) -> Dict[str, Any]:
        summary = {
            "mode": mode,
            "executed": True,
            "endpoint": self._config.get("endpoint"),
            "security_mode": self._config.get("security_mode"),
            "security_policy": self._config.get("security_policy"),
            "browse_root_node_ids": list(self._config.get("browse_root_node_ids") or ["i=85"]),
            "read_max_nodes": int(self._config.get("read_max_nodes", 25)),
            "discover_max_depth": int(self._config.get("discover_max_depth", 2)),
            "discover_max_nodes": int(self._config.get("discover_max_nodes", 50)),
            "supported_query_fields": ["node_id", "tag", "node_ids", "tags", "profile", "max_nodes", "domain", "dry_run"],
        }
        if mode == "dry_run" or not self.client:
            summary.update({
                "endpoint_count": 0,
                "namespace_count": 0,
                "namespaces_preview": [],
                "endpoints_preview": [],
                "objects_children": 0,
            })
            return summary
        namespaces = self._safe_get_namespaces()
        endpoints = self._safe_get_endpoints()
        summary.update({
            "endpoint_count": len(endpoints),
            "namespace_count": len(namespaces),
            "namespaces_preview": namespaces[:10],
            "endpoints_preview": endpoints[:5],
            "objects_children": self._safe_objects_children_count(),
        })
        return summary

    def _build_read_metadata(self, query: Dict[str, Any], requested: int, succeeded: int, failed: int) -> Dict[str, Any]:
        metadata = {
            "mode": "dry_run" if query.get("dry_run", False) or self._dry_run else "live",
            "endpoint": self._config.get("endpoint"),
            "requested_nodes": requested,
            "successful_nodes": succeeded,
            "failed_nodes": failed,
            "transport": "opcua",
            "coverage": self._coverage_summary(),
            "preflight_summary": self._session_meta.get("preflight_summary") or self._build_runtime_preflight(mode="dry_run" if self._dry_run else "live"),
        }
        if query.get("profile"):
            metadata["profile"] = query["profile"]
        return metadata

    def _coverage_summary(self) -> Dict[str, Any]:
        return {
            "implemented_path": "OPC UA northbound telemetry",
            "vendor": "Siemens",
            "product_family": self._config.get("family", "wincc") or "wincc",
            "variant": self._config.get("variant", "wincc_opcua") or "wincc_opcua",
        }

    def _safe_get_endpoints(self) -> List[Dict[str, Any]]:
        result = []
        try:
            getter = getattr(self.client, "connect_and_get_server_endpoints", None)
            endpoints = getter() if callable(getter) else []
            for endpoint in endpoints or []:
                result.append({
                    "endpoint_url": getattr(endpoint, "EndpointUrl", None),
                    "security_mode": str(getattr(endpoint, "SecurityMode", None)) if getattr(endpoint, "SecurityMode", None) is not None else None,
                    "security_policy_uri": getattr(endpoint, "SecurityPolicyUri", None),
                    "security_level": getattr(endpoint, "SecurityLevel", None),
                })
        except Exception:
            pass
        return result

    def _safe_get_namespaces(self) -> List[str]:
        try:
            getter = getattr(self.client, "get_namespace_array", None)
            values = getter() if callable(getter) else []
            return [str(item) for item in (values or [])]
        except Exception:
            return []

    def _safe_objects_children_count(self) -> int:
        try:
            objects_node = self._get_objects_node()
            if objects_node and hasattr(objects_node, "get_children"):
                return len(list(objects_node.get_children() or []))
        except Exception:
            pass
        return 0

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

    def _dry_run_record(self, node_id: str, value: Any) -> Dict[str, Any]:
        label = node_id.split(".")[-1] if "." in node_id else node_id
        return {
            "node_id": node_id,
            "browse_name": label,
            "display_name": label,
            "value": value,
            "value_type": self._infer_value_type(value),
            "quality": "good",
            "status_code": "Good",
            "source_timestamp": self.now_iso(),
            "server_timestamp": self.now_iso(),
        }

    def _infer_value_type(self, value: Any) -> str:
        if value is None:
            return "Null"
        if isinstance(value, bool):
            return "Boolean"
        if isinstance(value, int):
            return "Int64"
        if isinstance(value, float):
            return "Double"
        if isinstance(value, str):
            return "String"
        if isinstance(value, list):
            return "Array"
        if isinstance(value, dict):
            return "Object"
        return value.__class__.__name__

    def _quality_from_status(self, status_code: Optional[str]) -> str:
        status = str(status_code or "Good")
        if "Good" in status:
            return "good"
        if "Uncertain" in status:
            return "uncertain"
        return "bad"

    def _validate_profiles(self, value: Any) -> Dict[str, Dict[str, Any]]:
        if value in (None, ""):
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be a mapping or JSON object string") from exc
        if not isinstance(value, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        allowed_keys = {"node_id", "node_ids", "tag", "tags", "domain", "dry_run"}
        profiles: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - allowed_keys)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            profiles[str(name)] = dict(profile)
        return profiles

    def _host_from_endpoint(self, endpoint: str) -> str:
        trimmed = endpoint.replace("opc.tcp://", "", 1).replace("http://", "", 1).replace("https://", "", 1)
        return trimmed.split(":", 1)[0].split("/", 1)[0]

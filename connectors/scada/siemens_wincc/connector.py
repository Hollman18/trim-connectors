from __future__ import annotations

import logging
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from core.base_connector import BaseConnector
from core.errors import AuthError, ConfigError, ConnectorError, DiscoverError, ReadError, TransientConnectionError

logger = logging.getLogger(__name__)


class SiemensWinccConnector(BaseConnector):
    """Siemens WinCC connector implemented through OPC UA exposure.

    Covered scope:
    - WinCC Unified / Professional / PC Runtime when an OPC UA endpoint is exposed
    - Tag reads, health checks, and namespace discovery through OPC UA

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
            source = self.source(
                host=resolved["endpoint"],
                source_type="scada",
                vendor="siemens",
                extra={
                    "product": resolved.get("product", "wincc"),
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
                    "elapsed_seconds": round(time.time() - start, 3),
                }
                logger.info("WinCC dry-run connection prepared for %s", resolved["endpoint"])
                return True

            client = self._create_client(resolved)
            (_result, retry_meta) = self.with_retry(lambda: (client.connect() or True))
            self.client = client
            self.connected = True
            self._session_meta = {
                "mode": "live",
                "endpoint": resolved["endpoint"],
                "retry": retry_meta,
                "elapsed_seconds": round(time.time() - start, 3),
            }
            logger.info("Connected to WinCC OPC UA endpoint %s", resolved["endpoint"])
            return True
        except (ConfigError, AuthError) as exc:
            logger.warning("Invalid Siemens WinCC configuration: %s", exc)
        except Exception as exc:
            logger.exception("Failed to connect Siemens WinCC connector")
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
        source = self._last_source or self.source(host=self._config.get("endpoint", "unknown"), source_type="scada", vendor="siemens")
        try:
            if query.get("dry_run", False) or self._dry_run:
                requested_nodes = self._normalize_node_ids(query)
                if not requested_nodes:
                    requested_nodes = ["ns=3;s=Demo.Tag1"]
                records = [
                    {
                        "node_id": node_id,
                        "value": 42,
                        "status_code": "Good",
                        "source_timestamp": None,
                        "server_timestamp": None,
                    }
                    for node_id in requested_nodes
                ]
                return self.ok(
                    source,
                    "raw",
                    records,
                    {
                        "mode": "dry_run",
                        "endpoint": self._config.get("endpoint"),
                        "read_count": len(records),
                    },
                    time.time() - start,
                )

            if not self.connected or not self.client:
                return self.fail(source, "Not connected", time.time() - start, code="not_connected")

            node_ids = self._normalize_node_ids(query)
            if not node_ids:
                raise ReadError("At least one of node_id or node_ids must be provided")

            records: List[Dict[str, Any]] = []
            errors: List[Dict[str, Any]] = []
            for node_id in node_ids:
                try:
                    records.append(self._read_node(node_id))
                except Exception as exc:
                    logger.warning("WinCC read failed for %s: %s", node_id, exc)
                    errors.append({"node_id": node_id, "message": str(exc), "code": getattr(exc, "code", "read_error")})

            metadata = {
                "mode": "live",
                "endpoint": self._config.get("endpoint"),
                "requested": len(node_ids),
                "succeeded": len(records),
                "failed": len(errors),
                "transport": "opcua",
            }
            elapsed = time.time() - start
            if records and errors:
                return self.partial(source, "raw", records, metadata, elapsed, error={"code": "partial_read", "message": "Some nodes could not be read", "details": {"errors": errors}})
            if errors:
                first = errors[0]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"errors": errors})
            return self.ok(source, "raw", records, metadata, elapsed)
        except ConnectorError as exc:
            return self.fail(source, str(exc), time.time() - start, code=exc.code, details=getattr(exc, "details", {}))
        except Exception as exc:
            logger.exception("Unexpected WinCC read failure")
            return self.fail(source, str(exc), time.time() - start, code="exception")

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._config.get("endpoint", "unknown"), source_type="scada", vendor="siemens")
        try:
            if self._dry_run:
                return self.ok(source, "raw", [{"test": "dry_run", "endpoint": self._config.get("endpoint")}], {"mode": "dry_run", "transport": "opcua"}, time.time() - start)
            if not self.connected or not self.client:
                return self.fail(source, "Connection test failed", time.time() - start, code="not_connected")

            namespaces = []
            if hasattr(self.client, "get_namespace_array"):
                namespaces = list(self.client.get_namespace_array() or [])

            root_children = []
            objects_node = self._get_objects_node()
            if objects_node and hasattr(objects_node, "get_children"):
                root_children = list(objects_node.get_children() or [])

            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "endpoint": self._config.get("endpoint"),
                    "namespace_count": len(namespaces),
                    "objects_children": len(root_children),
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
            logger.exception("WinCC test failed")
            return self.fail(source, str(exc), time.time() - start, code="test_failed")

    def discover(self) -> list:
        if self._dry_run:
            return [
                {
                    "node_id": "ns=3;s=Demo.Tag1",
                    "browse_name": "Demo.Tag1",
                    "display_name": "Demo Tag 1",
                    "path": ["Objects", "Demo.Tag1"],
                    "children_count": 0,
                    "mode": "dry_run",
                },
                {
                    "node_id": "ns=3;s=Demo.Folder",
                    "browse_name": "Demo.Folder",
                    "display_name": "Demo Folder",
                    "path": ["Objects", "Demo.Folder"],
                    "children_count": 2,
                    "mode": "dry_run",
                },
            ]
        if not self.connected or not self.client:
            return []
        try:
            max_depth = int(self._config.get("discover_max_depth", 2))
            max_nodes = int(self._config.get("discover_max_nodes", 50))
            objects = self._get_objects_node()
            if not objects:
                return []
            discovered: List[Dict[str, Any]] = []
            self._browse_node(objects, depth=0, max_depth=max_depth, max_nodes=max_nodes, path=["Objects"], sink=discovered)
            return discovered
        except Exception as exc:
            logger.exception("WinCC discover failed")
            raise DiscoverError(str(exc))

    def disconnect(self) -> None:
        client = getattr(self, "client", None)
        if client and hasattr(client, "disconnect"):
            try:
                client.disconnect()
            except Exception:
                logger.debug("Ignoring disconnect failure for Siemens WinCC client", exc_info=True)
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
        if not endpoint.startswith(("opc.tcp://", "https://", "http://")):
            raise ConfigError("endpoint must start with opc.tcp://, http:// or https://")
        resolved["endpoint"] = endpoint
        resolved["host"] = host or endpoint
        from core.auth_manager import AuthManager
        AuthManager.validate_minimum_fields(self.auth_type, resolved)
        resolved.setdefault("port", port)
        resolved.setdefault("variant", "wincc_opcua")
        resolved.setdefault("product", "SIMATIC WinCC")
        resolved.setdefault("security_mode", "none")
        resolved.setdefault("security_policy", "None")
        resolved.setdefault("application_name", "trim-connectors-siemens-wincc")
        resolved.setdefault("discover_max_depth", 2)
        resolved.setdefault("discover_max_nodes", 50)
        resolved.setdefault("read_max_nodes", 25)
        self._validate_security_config(resolved)
        return resolved

    def _validate_security_config(self, config: Dict[str, Any]) -> None:
        max_nodes = int(config.get("read_max_nodes", 25))
        if max_nodes < 1 or max_nodes > 500:
            raise ConfigError("read_max_nodes must be between 1 and 500")
        discover_max_nodes = int(config.get("discover_max_nodes", 50))
        if discover_max_nodes < 1 or discover_max_nodes > 1000:
            raise ConfigError("discover_max_nodes must be between 1 and 1000")
        security_mode = str(config.get("security_mode", "none")).lower()
        if security_mode not in {"none", "sign", "signandencrypt", "sign_and_encrypt"}:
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
        security_mode = str(config.get("security_mode", "none")).lower()
        if security_mode == "none":
            return
        security_policy = str(config.get("security_policy", "Basic256Sha256"))
        certificate = config.get("certificate")
        private_key = config.get("private_key")
        security_string = f"{security_policy},{security_mode},{certificate},{private_key}"
        if hasattr(client, "set_security_string"):
            client.set_security_string(security_string)

    def _normalize_node_ids(self, query: Dict[str, Any]) -> List[str]:
        node_ids: List[str] = []
        if query.get("node_id"):
            node_ids.append(str(query["node_id"]))
        if isinstance(query.get("node_ids"), list):
            node_ids.extend(str(item) for item in query["node_ids"] if item)
        unique: List[str] = []
        seen = set()
        for item in node_ids:
            if item not in seen:
                unique.append(item)
                seen.add(item)
        max_nodes = int(query.get("max_nodes") or self._config.get("read_max_nodes", 25))
        if len(unique) > max_nodes:
            raise ReadError(f"Requested {len(unique)} nodes, above configured max of {max_nodes}")
        return unique

    def _read_node(self, node_id: str) -> Dict[str, Any]:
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
            "node_id": node_id,
            "browse_name": browse_name,
            "display_name": display_name,
            "value": self._serialize_value(value),
            "status_code": status_code,
            "source_timestamp": source_ts,
            "server_timestamp": server_ts,
        }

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

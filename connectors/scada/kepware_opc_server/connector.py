from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception


class KepwareOpcServerConnector(BaseConnector):
    connector_id = "kepware_opc_server"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 15
    max_retries = 2

    DEFAULT_PORT = 49320
    DEFAULT_PATH = ""
    DEFAULT_BROWSE_ROOT = "i=85"  # Objects folder
    SUPPORTED_SECURITY_MODES = {"none", "sign", "signandencrypt"}
    SUPPORTED_SECURITY_POLICIES = {
        "none",
        "basic128rsa15",
        "basic256",
        "basic256sha256",
        "aes128_sha256_rsaoaep",
        "aes256_sha256_rsapss",
    }

    client_factory = None

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            self.disconnect()
            prepared = dict(config or {})
            if prepared.get("endpoint") and not prepared.get("host"):
                try:
                    prepared["host"] = self._host_from_endpoint(str(prepared["endpoint"]))
                except Exception:
                    pass
            resolved = self.resolve_config(prepared)
            endpoint = self._resolve_endpoint(resolved)
            timeout_seconds = self._coerce_float(resolved.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
            self.timeout_seconds = int(timeout_seconds) if float(timeout_seconds).is_integer() else self.timeout_seconds
            self.retry_policy.total_time_budget_seconds = self._coerce_float(
                resolved.get("retry_total_time_budget_seconds", max(timeout_seconds, float(self.timeout_seconds))),
                field="retry_total_time_budget_seconds",
                minimum=0.0,
            )
            self.retry_policy.max_retries = self._coerce_int(resolved.get("max_retries", self.max_retries), field="max_retries", minimum=0)
            self.retry_policy.base_delay_seconds = self._coerce_float(
                resolved.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds),
                field="retry_base_delay_seconds",
                minimum=0.0,
            )
            self.retry_policy.backoff_multiplier = self._coerce_float(
                resolved.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier),
                field="retry_backoff_multiplier",
                minimum=1.0,
            )
            self.retry_policy.max_delay_seconds = self._coerce_float(
                resolved.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds),
                field="retry_max_delay_seconds",
                minimum=0.0,
            )

            security_mode = self._normalize_security_mode(resolved.get("security_mode", "None"))
            security_policy = self._normalize_security_policy(resolved.get("security_policy", "None"))
            auth_mode = self._normalize_auth_mode(resolved)

            source = self.source(
                host=endpoint,
                source_type="scada",
                vendor="kepware",
                extra={
                    "protocol": "opcua",
                    "server_type": "kepware_kepserverex",
                    "port": self._coerce_int(resolved.get("port", self.DEFAULT_PORT), field="port", minimum=1),
                    "security_mode": security_mode,
                    "security_policy": security_policy,
                },
            )

            self.config = {
                "endpoint": endpoint,
                "host": resolved.get("host") or self._host_from_endpoint(endpoint),
                "port": self._coerce_int(resolved.get("port", self.DEFAULT_PORT), field="port", minimum=1),
                "path": str(resolved.get("path", self.DEFAULT_PATH) or ""),
                "timeout_seconds": timeout_seconds,
                "session_timeout_seconds": self._coerce_float(resolved.get("session_timeout_seconds", 60.0), field="session_timeout_seconds", minimum=1.0),
                "username": resolved.get("username"),
                "password": resolved.get("password"),
                "auth_mode": auth_mode,
                "security_mode": security_mode,
                "security_policy": security_policy,
                "certificate_path": resolved.get("certificate_path"),
                "private_key_path": resolved.get("private_key_path"),
                "server_certificate_path": resolved.get("server_certificate_path"),
                "application_uri": resolved.get("application_uri"),
                "application_name": resolved.get("application_name", "trim-connectors-kepware"),
                "dry_run": self._coerce_bool(resolved.get("dry_run", False), field="dry_run"),
                "browse_root_node_ids": self._coerce_str_list(resolved.get("browse_root_node_ids") or [self.DEFAULT_BROWSE_ROOT], field="browse_root_node_ids"),
                "browse_max_depth": self._coerce_int(resolved.get("browse_max_depth", 2), field="browse_max_depth", minimum=0),
                "browse_max_children": self._coerce_int(resolved.get("browse_max_children", 50), field="browse_max_children", minimum=1),
                "discover_max_nodes": self._coerce_int(resolved.get("discover_max_nodes", 200), field="discover_max_nodes", minimum=1),
                "read_max_nodes": self._coerce_int(resolved.get("read_max_nodes", 100), field="read_max_nodes", minimum=1),
                "profiles": self._validate_profiles(resolved.get("profiles")),
                "server_type": "kepware_kepserverex",
            }

            if self.config["dry_run"]:
                self.connected = True
                self.client = {"mode": "dry_run", "endpoint": endpoint}
                log_event("info", "kepware_opc_server.connect.dry_run", connector=self.connector_id, source=source)
                return True

            client = self._build_client(self.config)

            def _do_connect():
                client.connect()
                return True

            (_result, meta) = self.with_retry(_do_connect)
            self.client = client
            self.connected = True
            log_event(
                "info",
                "kepware_opc_server.connect.success",
                connector=self.connector_id,
                endpoint=endpoint,
                auth_mode=auth_mode,
                security_mode=security_mode,
                security_policy=security_policy,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "kepware_opc_server.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_config(config),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        client = self.client
        if client and hasattr(client, "disconnect"):
            try:
                client.disconnect()
            except Exception:
                pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="kepware", extra={"protocol": "opcua", "server_type": "kepware_kepserverex"})
        try:
            effective_query = self._apply_profile(query)
            node_ids = self._resolve_node_ids(effective_query)
            if effective_query.get("dry_run", False):
                records = [self._dry_run_record(node_id=node_id, value=index + 1) for index, node_id in enumerate(node_ids)]
                metadata = {
                    "mode": "dry_run",
                    "endpoint": self.config.get("endpoint") or self._last_source.get("host"),
                    "requested_nodes": len(node_ids),
                    "query_node_ids": node_ids,
                    "server_type": self.config.get("server_type", "kepware_kepserverex"),
                }
                if effective_query.get("profile"):
                    metadata["profile"] = effective_query["profile"]
                return self.ok(source, str(effective_query.get("domain", "raw")), records, metadata, time.time() - start)

            self._ensure_connected()
            max_nodes = self.config.get("read_max_nodes", 100)
            if len(node_ids) > max_nodes:
                raise ConfigError(f"Requested {len(node_ids)} nodes but read_max_nodes is {max_nodes}")

            records: List[Dict[str, Any]] = []
            issues: List[Dict[str, Any]] = []
            for node_id in node_ids:
                try:
                    records.append(self._read_single_node(node_id))
                except Exception as exc:
                    issues.append({
                        "node_id": node_id,
                        "error": self._error_payload(exc),
                    })

            metadata = {
                "endpoint": self.config.get("endpoint"),
                "requested_nodes": len(node_ids),
                "query_node_ids": node_ids,
                "successful_nodes": len(records),
                "failed_nodes": len(issues),
                "server_type": self.config.get("server_type", "kepware_kepserverex"),
            }
            if effective_query.get("profile"):
                metadata["profile"] = effective_query["profile"]
            if issues and records:
                return self.partial(
                    source,
                    str(effective_query.get("domain", "raw")),
                    records,
                    metadata,
                    time.time() - start,
                    error={"code": "partial_read", "message": "Some OPC UA nodes could not be read", "details": {"issues": issues}},
                )
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], time.time() - start, code=first["code"], details={"issues": issues, "query_node_ids": node_ids})
            return self.ok(source, str(effective_query.get("domain", "raw")), records, metadata, time.time() - start)
        except Exception as exc:
            error_payload = self._error_payload(exc)
            log_event("error", "kepware_opc_server.read.failed", connector=self.connector_id, error=error_payload, query=self._sanitize_config(query), source=source)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="kepware", extra={"protocol": "opcua", "server_type": "kepware_kepserverex"})
        try:
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "endpoint": self.config.get("endpoint"),
                        "server_type": "kepware_kepserverex",
                        "transport": "opc.tcp",
                        "auth_mode": self.config.get("auth_mode"),
                    }],
                    {"mode": "dry_run", "protocol": "opcua", "server_type": "kepware_kepserverex"},
                    time.time() - start,
                )
            self._ensure_connected()
            endpoints = self._safe_get_endpoints()
            namespaces = self._safe_get_namespaces()
            objects_children = self._safe_objects_children_count()
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "endpoint": self.config.get("endpoint"),
                    "server_type": "kepware_kepserverex",
                    "transport": "opc.tcp",
                    "endpoint_count": len(endpoints),
                    "namespace_count": len(namespaces),
                    "objects_children": objects_children,
                }],
                {
                    "protocol": "opcua",
                    "server_type": "kepware_kepserverex",
                    "security_mode": self.config.get("security_mode"),
                    "security_policy": self.config.get("security_policy"),
                    "endpoints_preview": endpoints[:5],
                    "namespaces_preview": namespaces[:10],
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="scada", vendor="kepware", extra={"protocol": "opcua", "server_type": "kepware_kepserverex"})
        root_node_ids = (self.config.get("browse_root_node_ids") or [self.DEFAULT_BROWSE_ROOT]) if self.config else [self.DEFAULT_BROWSE_ROOT]
        max_depth = self.config.get("browse_max_depth", 2) if self.config else 2
        max_children = self.config.get("browse_max_children", 50) if self.config else 50
        discover_max_nodes = self.config.get("discover_max_nodes", 200) if self.config else 200

        static_notes = {
            "type": "notes",
            "source": source,
            "server": "KEPServerEX / Kepware",
            "transport": "OPC UA",
            "relation": [
                "Kepware is typically consumed here through its OPC UA server endpoint, not through each underlying device driver directly.",
                "Kepware can speak many southbound protocols to PLCs/devices, but this connector reads the unified northbound OPC UA exposure.",
                "Administrative REST or configuration APIs, if present via optional Kepware modules, are out of scope for this runtime connector.",
            ],
            "metadata": {
                "server_type": "kepware_kepserverex",
                "default_port": self.DEFAULT_PORT,
            },
        }

        if self.config.get("dry_run"):
            return [
                static_notes,
                {
                    "type": "browse_preview",
                    "source": source,
                    "items": [
                        {"node_id": "ns=2;s=Channel1.Device1.Tag1", "browse_name": "Tag1", "display_name": "Tag1", "node_class": "Variable", "depth": 1, "parent_node_id": "i=85"},
                        {"node_id": "ns=2;s=Channel1.Device1.Tag2", "browse_name": "Tag2", "display_name": "Tag2", "node_class": "Variable", "depth": 1, "parent_node_id": "i=85"},
                    ],
                    "metadata": {"mode": "dry_run", "server_type": "kepware_kepserverex", "root_node_ids": root_node_ids, "browse_max_depth": max_depth},
                },
            ]

        try:
            self._ensure_connected()
            items: List[Dict[str, Any]] = [static_notes]
            browsed: List[Dict[str, Any]] = []
            for root_node_id in root_node_ids:
                if len(browsed) >= discover_max_nodes:
                    break
                node = self.client.get_node(root_node_id)
                browsed.extend(
                    self._browse_node(
                        node=node,
                        depth=0,
                        max_depth=max_depth,
                        max_children=max_children,
                        max_nodes=discover_max_nodes,
                        current_count=len(browsed),
                        parent_node_id=None,
                    )
                )
            items.append({
                "type": "browse_preview",
                "source": source,
                "items": browsed,
                "metadata": {
                    "server_type": "kepware_kepserverex",
                    "root_node_ids": root_node_ids,
                    "browse_max_depth": max_depth,
                    "browse_max_children": max_children,
                    "discover_max_nodes": discover_max_nodes,
                    "count": len(browsed),
                },
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective_query = dict(query or {})
        profile_name = effective_query.get("profile")
        if profile_name in (None, ""):
            return effective_query
        profiles = self.config.get("profiles", {})
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective_query)
        merged["profile"] = str(profile_name)
        return merged

    def _resolve_node_ids(self, query: Dict[str, Any]) -> List[str]:
        if query.get("node_id") not in (None, ""):
            return [str(query["node_id"])]
        if query.get("tag") not in (None, ""):
            return [str(query["tag"])]
        node_ids = query.get("node_ids") or query.get("tags")
        if isinstance(node_ids, str):
            try:
                parsed = json.loads(node_ids)
                if isinstance(parsed, list):
                    node_ids = parsed
                else:
                    node_ids = [node_ids]
            except json.JSONDecodeError:
                node_ids = [part.strip() for part in node_ids.split(",") if part.strip()]
        if not node_ids:
            raise ConfigError("Provide node_id, tag, node_ids or tags")
        if not isinstance(node_ids, list):
            raise ConfigError("node_ids/tags must be a list or JSON array string")
        normalized = [str(item) for item in node_ids if str(item).strip()]
        if not normalized:
            raise ConfigError("At least one non-empty node_id/tag is required")
        return normalized

    def _build_client(self, config: Dict[str, Any]):
        factory = self.client_factory
        if factory is None:
            try:
                from asyncua.sync import Client
            except Exception as exc:
                raise ConfigError("asyncua is required for live Kepware OPC UA connectivity") from exc
            factory = Client

        client = factory(url=config["endpoint"], timeout=config["timeout_seconds"])
        if hasattr(client, "session_timeout"):
            try:
                client.session_timeout = int(float(config["session_timeout_seconds"]) * 1000)
            except Exception:
                pass
        if config.get("application_uri") and hasattr(client, "application_uri"):
            client.application_uri = config["application_uri"]
        if config.get("application_name") and hasattr(client, "name"):
            client.name = config["application_name"]

        auth_mode = config.get("auth_mode", "anonymous")
        if auth_mode == "username":
            if hasattr(client, "set_user"):
                client.set_user(str(config.get("username", "")))
            if hasattr(client, "set_password"):
                client.set_password(str(config.get("password", "")))

        if config.get("security_mode") != "None" or config.get("security_policy") != "None":
            certificate_path = config.get("certificate_path")
            private_key_path = config.get("private_key_path")
            if not certificate_path or not private_key_path:
                raise ConfigError("certificate_path and private_key_path are required when OPC UA security is enabled")
            security_parts = [config["security_policy"], config["security_mode"], certificate_path, private_key_path]
            if config.get("server_certificate_path"):
                security_parts.append(config["server_certificate_path"])
            if hasattr(client, "set_security_string"):
                client.set_security_string(",".join(str(part) for part in security_parts))
            else:
                raise ConfigError("Installed asyncua client does not expose set_security_string for secure OPC UA setup")

        return client

    def _ensure_connected(self) -> None:
        if not self.connected or not self.client:
            raise ConfigError("Connector is not connected")

    def _read_single_node(self, node_id: str) -> Dict[str, Any]:
        def _do_read():
            node = self.client.get_node(node_id)
            if hasattr(node, "read_data_value"):
                return node, node.read_data_value()
            if hasattr(node, "get_data_value"):
                return node, node.get_data_value()
            return node, node.read_value()

        try:
            (node, data_value), meta = self.with_retry(_do_read)
        except Exception as exc:
            if is_transient_exception(exc):
                self._reconnect()
                (node, data_value), meta = self.with_retry(_do_read)
            else:
                raise

        raw_value = self._extract_data_value_payload(data_value)
        status_code = self._extract_status_code(data_value)
        source_timestamp = self._normalize_timestamp(getattr(data_value, "SourceTimestamp", None))
        server_timestamp = self._normalize_timestamp(getattr(data_value, "ServerTimestamp", None))

        browse_name = self._safe_attr(node, "read_browse_name")
        display_name = self._safe_attr(node, "read_display_name")
        data_type = self._safe_attr(node, "read_data_type_as_variant_type")

        return {
            "node_id": node_id,
            "browse_name": self._name_to_string(browse_name),
            "display_name": self._name_to_string(display_name),
            "value": self._normalize_value(raw_value),
            "variant_type": self._name_to_string(getattr(getattr(data_value, "Value", None), "VariantType", None)) or self._name_to_string(data_type),
            "data_type": self._name_to_string(data_type),
            "status_code": status_code,
            "quality": "good" if "Good" in status_code else "uncertain" if "Uncertain" in status_code else "bad",
            "source_timestamp": source_timestamp,
            "server_timestamp": server_timestamp,
            "attempts": meta["attempts"],
        }

    def _extract_data_value_payload(self, data_value: Any) -> Any:
        if hasattr(data_value, "Value"):
            wrapped = getattr(data_value, "Value", None)
            if hasattr(wrapped, "Value"):
                return getattr(wrapped, "Value", None)
            return wrapped
        return data_value

    def _extract_status_code(self, data_value: Any) -> str:
        status = getattr(data_value, "StatusCode", None)
        if status is None:
            return "Good"
        return getattr(status, "name", None) or str(status)

    def _safe_get_endpoints(self) -> List[Dict[str, Any]]:
        result = []
        try:
            getter = getattr(self.client, "connect_and_get_server_endpoints", None)
            endpoints = getter() if callable(getter) else []
            for endpoint in endpoints or []:
                result.append({
                    "endpoint_url": getattr(endpoint, "EndpointUrl", None),
                    "security_mode": self._name_to_string(getattr(endpoint, "SecurityMode", None)),
                    "security_policy_uri": getattr(endpoint, "SecurityPolicyUri", None),
                    "security_level": getattr(endpoint, "SecurityLevel", None),
                })
        except Exception:
            pass
        return result

    def _safe_get_namespaces(self) -> List[str]:
        try:
            getter = getattr(self.client, "get_namespace_array", None)
            namespaces = getter() if callable(getter) else []
            return [str(item) for item in (namespaces or [])]
        except Exception:
            return []

    def _safe_objects_children_count(self) -> int:
        try:
            objects = None
            if hasattr(self.client, "nodes") and getattr(self.client.nodes, "objects", None) is not None:
                objects = self.client.nodes.objects
            elif hasattr(self.client, "get_node"):
                objects = self.client.get_node(self.DEFAULT_BROWSE_ROOT)
            children = objects.get_children() if objects and hasattr(objects, "get_children") else []
            return len(children or [])
        except Exception:
            return 0

    def _browse_node(self, node: Any, depth: int, max_depth: int, max_children: int, max_nodes: int, current_count: int, parent_node_id: Optional[str]) -> List[Dict[str, Any]]:
        node_id = self._safe_node_id(node)
        entry = {
            "node_id": node_id,
            "browse_name": self._name_to_string(self._safe_attr(node, "read_browse_name")),
            "display_name": self._name_to_string(self._safe_attr(node, "read_display_name")),
            "node_class": self._name_to_string(self._safe_attr(node, "read_node_class")),
            "depth": depth,
            "parent_node_id": parent_node_id,
        }
        items = [entry]
        if depth >= max_depth or current_count + len(items) >= max_nodes:
            return items
        children = self._safe_attr(node, "get_children") or []
        if isinstance(children, list):
            children = children[:max_children]
        for child in children:
            if current_count + len(items) >= max_nodes:
                break
            items.extend(self._browse_node(child, depth + 1, max_depth, max_children, max_nodes, current_count + len(items), node_id))
        return items

    def _reconnect(self) -> None:
        if not self.config:
            raise ConfigError("No saved configuration to reconnect")
        reconnect_config = dict(self.config)
        log_event("warning", "kepware_opc_server.reconnect.attempt", connector=self.connector_id, endpoint=reconnect_config.get("endpoint"))
        self.disconnect()
        reconnect_config["dry_run"] = False
        if not self.connect(reconnect_config):
            raise TransientConnectionError("Reconnection to Kepware OPC UA endpoint failed", details={"endpoint": reconnect_config.get("endpoint")})

    def _resolve_endpoint(self, config: Dict[str, Any]) -> str:
        endpoint = config.get("endpoint")
        host = config.get("host")
        if endpoint:
            endpoint = str(endpoint).strip()
            if not endpoint.startswith("opc.tcp://"):
                raise ConfigError("endpoint must start with opc.tcp://")
            return endpoint.rstrip("/")
        if not host:
            raise ConfigError("host or endpoint is required")
        port = self._coerce_int(config.get("port", self.DEFAULT_PORT), field="port", minimum=1)
        if port > 65535:
            raise ConfigError("port must be <= 65535")
        path = str(config.get("path", self.DEFAULT_PATH) or "").strip()
        path = f"/{path.lstrip('/')}" if path else ""
        return f"opc.tcp://{host}:{port}{path}".rstrip("/")

    def _host_from_endpoint(self, endpoint: str) -> str:
        trimmed = endpoint.replace("opc.tcp://", "", 1)
        return trimmed.split(":", 1)[0].split("/", 1)[0]

    def _safe_node_id(self, node: Any) -> Optional[str]:
        value = getattr(node, "nodeid", None)
        return self._name_to_string(value)

    def _normalize_security_mode(self, value: Any) -> str:
        raw = str(value or "None").strip()
        normalized = raw.lower().replace("_", "")
        if normalized not in self.SUPPORTED_SECURITY_MODES:
            raise ConfigError("security_mode must be one of: None, Sign, SignAndEncrypt")
        mapping = {"none": "None", "sign": "Sign", "signandencrypt": "SignAndEncrypt"}
        return mapping[normalized]

    def _normalize_security_policy(self, value: Any) -> str:
        raw = str(value or "None").strip()
        normalized = raw.lower().replace("-", "_").replace("/", "_")
        normalized = normalized.replace("http://opcfoundation.org/ua/securitypolicy#", "")
        normalized = normalized.replace("https://opcfoundation.org/ua/securitypolicy#", "")
        normalized = normalized.replace("_", "")
        if normalized not in {item.replace("_", "") for item in self.SUPPORTED_SECURITY_POLICIES}:
            raise ConfigError("Unsupported security_policy for OPC UA/Kepware")
        if normalized == "none":
            return "None"
        mapping = {
            "basic128rsa15": "Basic128Rsa15",
            "basic256": "Basic256",
            "basic256sha256": "Basic256Sha256",
            "aes128sha256rsaoaep": "Aes128_Sha256_RsaOaep",
            "aes256sha256rsapss": "Aes256_Sha256_RsaPss",
        }
        return mapping[normalized]

    def _normalize_auth_mode(self, config: Dict[str, Any]) -> str:
        username = config.get("username")
        password = config.get("password")
        if username in (None, "") and password in (None, ""):
            return "anonymous"
        if username in (None, ""):
            raise ConfigError("username is required when password is provided")
        if password in (None, ""):
            raise ConfigError("password is required when username is provided")
        return "username"

    def _normalize_value(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, bytes):
            return value.hex()
        if isinstance(value, list):
            return [self._normalize_value(item) for item in value]
        if isinstance(value, tuple):
            return [self._normalize_value(item) for item in value]
        if isinstance(value, dict):
            return {str(k): self._normalize_value(v) for k, v in value.items()}
        return str(value)

    def _normalize_timestamp(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except Exception:
                return str(value)
        if hasattr(value, "strftime"):
            try:
                return value.strftime("%Y-%m-%dT%H:%M:%SZ")
            except Exception:
                return str(value)
        return str(value)

    def _name_to_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = getattr(value, "Text", None)
        if text not in (None, ""):
            return str(text)
        name = getattr(value, "Name", None)
        if name not in (None, ""):
            return str(name)
        to_string = getattr(value, "to_string", None)
        if callable(to_string):
            try:
                return str(to_string())
            except Exception:
                pass
        return str(value)

    def _dry_run_record(self, node_id: str, value: Any) -> Dict[str, Any]:
        tag_name = node_id.split(".")[-1] if "." in node_id else node_id
        return {
            "node_id": node_id,
            "browse_name": tag_name,
            "display_name": tag_name,
            "value": value,
            "variant_type": "Int32",
            "data_type": "Int32",
            "status_code": "Good",
            "quality": "good",
            "source_timestamp": self.now_iso(),
            "server_timestamp": self.now_iso(),
            "attempts": 1,
        }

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

    def _coerce_str_list(self, value: Any, *, field: str) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            items = value
        elif isinstance(value, str):
            try:
                parsed = json.loads(value)
                items = parsed if isinstance(parsed, list) else [value]
            except json.JSONDecodeError:
                items = [part.strip() for part in value.split(",") if part.strip()]
        else:
            raise ConfigError(f"{field} must be a list or JSON array string")
        normalized = [str(item) for item in items if str(item).strip()]
        if not normalized:
            raise ConfigError(f"{field} must contain at least one non-empty value")
        return normalized

    def _safe_attr(self, obj: Any, attr: str, default: Any = None, callable_result: bool = True) -> Any:
        value = getattr(obj, attr, default)
        if callable_result and callable(value):
            try:
                return value()
            except Exception:
                return default
        return value

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, ConfigError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ReadError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, DiscoverError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, PermanentConnectionError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, TransientConnectionError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "exception", "message": str(exc) or exc.__class__.__name__, "details": {"exception_type": exc.__class__.__name__}}

    def _sanitize_config(self, payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        sanitized: Dict[str, Any] = {}
        for key, value in dict(payload or {}).items():
            if str(key).lower() in {"password", "private_key_path"}:
                sanitized[key] = "***" if value not in (None, "") else value
            else:
                sanitized[key] = value
        return sanitized

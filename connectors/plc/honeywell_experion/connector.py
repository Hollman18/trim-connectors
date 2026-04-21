from __future__ import annotations

import json
import time
from typing import Any, Dict, List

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

    def connect(self, config: dict) -> bool:
        try:
            prepared = self._normalize_experion_config(config)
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
            return False

    def read(self, query: dict) -> dict:
        return super().read(self._normalize_read_query(query))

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
                    }
                )
            metadata = dict(payload.get("data", {}).get("metadata") or {})
            metadata.update(
                {
                    "coverage": "opcua_northbound_points",
                    "excluded": [
                        "proprietary_honeywell_admin_apis",
                        "historian_specific_apis",
                        "writes_commands_subscriptions",
                    ],
                }
            )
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
                }
            )

        if self.config.get("dry_run"):
            items.append(
                {
                    "type": "browse_preview",
                    "source": source,
                    "items": [
                        {"node_id": "i=85", "browse_name": "Objects", "display_name": "Objects", "node_class": "Object", "depth": 0, "parent_node_id": None},
                        {"node_id": "ns=2;s=Area1.Unit101.PV", "browse_name": "PV", "display_name": "PV", "node_class": "Variable", "depth": 1, "parent_node_id": "i=85"},
                        {"node_id": "ns=2;s=Area1.Unit101.MODE", "browse_name": "MODE", "display_name": "MODE", "node_class": "Variable", "depth": 1, "parent_node_id": "i=85"},
                    ],
                    "metadata": {
                        "mode": "dry_run",
                        "coverage": "opcua_northbound_points",
                        "point_namespace_hint": self.config.get("point_namespace_hint"),
                    },
                }
            )
            return items

        try:
            live_items = super().discover()
            for item in live_items:
                if item.get("type") == "notes":
                    continue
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
        return prepared

    def _normalize_profiles(self, profiles: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        normalized: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            item = dict(profile)
            if item.get("point_name") is not None and item.get("node_id") is None:
                item["node_id"] = item.pop("point_name")
            if item.get("point_names") is not None and item.get("node_ids") is None:
                item["node_ids"] = item.pop("point_names")
            if item.get("point_id") is not None and item.get("node_id") is None:
                item["node_id"] = item.pop("point_id")
            if item.get("point_ids") is not None and item.get("node_ids") is None:
                item["node_ids"] = item.pop("point_ids")
            normalized[str(name)] = item
        return normalized

    def _normalize_read_query(self, query: dict) -> Dict[str, Any]:
        effective = dict(query or {})
        if effective.get("point_name") is not None and effective.get("node_id") is None:
            effective["node_id"] = effective.pop("point_name")
        if effective.get("point_id") is not None and effective.get("node_id") is None:
            effective["node_id"] = effective.pop("point_id")
        if effective.get("point_names") is not None and effective.get("node_ids") is None:
            effective["node_ids"] = effective.pop("point_names")
        if effective.get("point_ids") is not None and effective.get("node_ids") is None:
            effective["node_ids"] = effective.pop("point_ids")
        return effective

    def _optional_string(self, value: Any):
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

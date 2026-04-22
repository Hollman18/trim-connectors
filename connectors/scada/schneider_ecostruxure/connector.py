from __future__ import annotations

import time
from typing import Any, Dict, List

from connectors.ot.opcua.connector import OPCUAConnector
from core.errors import ConfigError, DiscoverError
from core.logging import log_event


class SchneiderEcostruxureConnector(OPCUAConnector):
    """
    Schneider Electric EcoStruxure northbound connector.

    Local implementation scope:
    - Generic OPC UA exposure from EcoStruxure systems/gateways where a standard
      OPC UA endpoint is available to Trim.
    - Covers connect/test/read/discover with the hardened asyncua-based runtime
      already proven in the generic opcua connector.

    Explicitly not covered here:
    - Proprietary or family-specific REST/SOAP/SmartConnector APIs.
    - Engineering/configuration workflows.
    - Southbound device protocols hidden behind EcoStruxure unless they are
      already exposed northbound as OPC UA.
    """

    connector_id = "schneider_ecostruxure"
    auth_type = "credentials"
    category = "scada"
    timeout_seconds = 15
    max_retries = 2

    DEFAULT_PORT = 4840
    DEFAULT_PATH = ""
    DEFAULT_BROWSE_ROOT = "i=85"
    VALID_FAMILIES = {
        "generic_opcua",
        "machine_expert",
        "power_operation",
        "building_operation",
        "geo_scada",
        "power_monitoring_expert",
    }
    FAMILY_ALIASES = {
        "generic": "generic_opcua",
        "opcua": "generic_opcua",
        "ecostruxure_machine_expert": "machine_expert",
        "machine expert": "machine_expert",
        "ecostruxure_power_operation": "power_operation",
        "power operation": "power_operation",
        "ecostruxure_building_operation": "building_operation",
        "building operation": "building_operation",
        "power monitoring expert": "power_monitoring_expert",
        "pme": "power_monitoring_expert",
    }

    def connect(self, config: dict) -> bool:
        prepared = dict(config or {})
        try:
            family = self._normalize_family(prepared.get("family") or prepared.get("product_family") or prepared.get("deployment_profile"))
            if prepared.get("endpoint") and not prepared.get("host"):
                try:
                    prepared["host"] = self._host_from_endpoint(str(prepared["endpoint"]))
                except Exception:
                    pass

            prepared.setdefault("vendor", "schneider_electric")
            prepared.setdefault("browse_root_node_ids", [self.DEFAULT_BROWSE_ROOT])
            prepared.setdefault("application_name", "trim-connectors-schneider-ecostruxure")
            prepared.setdefault("preflight_on_connect", True)

            connected = super().connect(prepared)
            if not connected:
                return False

            self.config["family"] = family
            self.config["deployment_profile"] = family
            self.config["vendor"] = "schneider_electric"
            self.config["site"] = prepared.get("site")
            self.config["asset"] = prepared.get("asset")
            self.config["preflight_on_connect"] = bool(prepared.get("preflight_on_connect", True))
            self.config["namespace_hints"] = self._coerce_str_list(prepared.get("namespace_hints") or [], field="namespace_hints") if prepared.get("namespace_hints") not in (None, "") else []
            self._last_source = self.source(
                host=self.config.get("endpoint") or self._last_source.get("host"),
                source_type="scada",
                vendor="schneider_electric",
                extra={
                    "protocol": "opcua",
                    "port": self.config.get("port", self.DEFAULT_PORT),
                    "family": family,
                    "security_mode": self.config.get("security_mode"),
                    "security_policy": self.config.get("security_policy"),
                },
            )
            self.config["preflight_summary"] = self._runtime_preflight(mode="dry_run" if self.config.get("dry_run") else "live") if self.config.get("dry_run") or self.config.get("preflight_on_connect", True) else {"mode": "live", "executed": False, "reason": "disabled"}
            log_event(
                "info",
                "schneider_ecostruxure.connect.profile_selected",
                connector=self.connector_id,
                endpoint=self.config.get("endpoint"),
                family=family,
                namespace_hints=self.config.get("namespace_hints", []),
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "schneider_ecostruxure.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_config(prepared),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def read(self, query: dict) -> dict:
        payload = super().read(query)
        metadata = payload.get("data", {}).get("metadata") if isinstance(payload.get("data"), dict) else None
        if isinstance(metadata, dict):
            metadata.setdefault("coverage", self._coverage_summary())
            metadata.setdefault("preflight_summary", self.config.get("preflight_summary") or self._runtime_preflight(mode="dry_run" if self.config.get("dry_run") else "live"))
            metadata.setdefault("namespace_hints", list(self.config.get("namespace_hints") or []))
            metadata.setdefault("supported_query_fields", ["node_id", "tag", "node_ids", "tags", "profile", "domain", "dry_run"])
        return payload

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="scada", vendor="schneider_electric", extra={"protocol": "opcua"})
        try:
            family = self.config.get("family", "generic_opcua")
            if self.config.get("dry_run"):
                preflight_summary = self.config.get("preflight_summary") or self._runtime_preflight(mode="dry_run")
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "endpoint": self.config.get("endpoint"),
                        "transport": "opc.tcp",
                        "family": family,
                        "auth_mode": self.config.get("auth_mode"),
                    }],
                    {
                        "mode": "dry_run",
                        "protocol": "opcua",
                        "coverage": self._coverage_summary(),
                        "preflight_summary": preflight_summary,
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            preflight_summary = self._runtime_preflight(mode="live")
            self.config["preflight_summary"] = preflight_summary
            namespaces = preflight_summary.get("namespaces_preview_full") or self._safe_get_namespaces()
            namespace_hints = self.config.get("namespace_hints") or []
            matched_hints = [hint for hint in namespace_hints if any(hint.lower() in ns.lower() for ns in namespaces)]
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "endpoint": self.config.get("endpoint"),
                    "transport": "opc.tcp",
                    "family": family,
                    "endpoint_count": preflight_summary.get("endpoint_count", 0),
                    "namespace_count": preflight_summary.get("namespace_count", 0),
                    "objects_children": preflight_summary.get("objects_children", 0),
                    "matched_namespace_hints": matched_hints,
                }],
                {
                    "protocol": "opcua",
                    "coverage": self._coverage_summary(),
                    "security_mode": self.config.get("security_mode"),
                    "security_policy": self.config.get("security_policy"),
                    "preflight_summary": preflight_summary,
                    "namespace_hints": namespace_hints,
                },
                time.time() - start,
            )
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="scada", vendor="schneider_electric", extra={"protocol": "opcua"})
        family = self.config.get("family", "generic_opcua") if self.config else "generic_opcua"
        root_node_ids = (self.config.get("browse_root_node_ids") or [self.DEFAULT_BROWSE_ROOT]) if self.config else [self.DEFAULT_BROWSE_ROOT]
        max_depth = self.config.get("browse_max_depth", 2) if self.config else 2
        max_children = self.config.get("browse_max_children", 50) if self.config else 50
        discover_max_nodes = self.config.get("discover_max_nodes", 200) if self.config else 200

        static_notes = {
            "type": "notes",
            "source": source,
            "transport": "OPC UA",
            "family": family,
            "coverage": self._coverage_summary(),
            "relation": [
                "This connector intentionally targets Schneider Electric EcoStruxure deployments that expose a standard OPC UA server/gateway to northbound clients.",
                "It is the most realistic common denominator across EcoStruxure variants for local implementation without depending on product-specific licensed SDKs or site-specific HTTP customizations.",
                "If a specific EcoStruxure family only exposes proprietary REST, SOAP, SmartConnector, Web Services or engineering APIs, that path is outside the implemented scope of this connector and should become its own connector when justified.",
            ],
        }

        family_notes = {
            "type": "coverage",
            "source": source,
            "family": family,
            "supported_today": self._supported_today(family),
            "out_of_scope": self._out_of_scope(),
        }

        if self.config.get("dry_run"):
            return [
                static_notes,
                family_notes,
                {
                    "type": "browse_preview",
                    "source": source,
                    "items": self._dry_run_discovery_items(family),
                    "metadata": {
                        "mode": "dry_run",
                        "root_node_ids": root_node_ids,
                        "browse_max_depth": max_depth,
                        "family": family,
                        "preflight_summary": self.config.get("preflight_summary") or self._runtime_preflight(mode="dry_run"),
                    },
                },
            ]

        try:
            self._ensure_connected()
            items: List[Dict[str, Any]] = [static_notes, family_notes]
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
                    "root_node_ids": root_node_ids,
                    "browse_max_depth": max_depth,
                    "browse_max_children": max_children,
                    "discover_max_nodes": discover_max_nodes,
                    "family": family,
                    "count": len(browsed),
                    "preflight_summary": self.config.get("preflight_summary") or self._runtime_preflight(mode="live"),
                },
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc)) from exc

    def _normalize_family(self, value: Any) -> str:
        raw = str(value or "generic_opcua").strip().lower().replace("-", "_")
        raw = self.FAMILY_ALIASES.get(raw, raw)
        if raw not in self.VALID_FAMILIES:
            raise ConfigError(
                "family must be one of: generic_opcua, machine_expert, power_operation, building_operation, geo_scada, power_monitoring_expert"
            )
        return raw

    def _coverage_summary(self) -> Dict[str, Any]:
        return {
            "implemented_path": "OPC UA northbound telemetry",
            "vendor": "Schneider Electric",
            "product_family": self.config.get("family", "generic_opcua") if self.config else "generic_opcua",
        }

    def _runtime_preflight(self, mode: str) -> Dict[str, Any]:
        summary = {
            "mode": mode,
            "executed": True,
            "endpoint": self.config.get("endpoint") if self.config else None,
            "family": self.config.get("family", "generic_opcua") if self.config else "generic_opcua",
            "namespace_hints": list((self.config or {}).get("namespace_hints") or []),
            "browse_root_node_ids": list((self.config or {}).get("browse_root_node_ids") or [self.DEFAULT_BROWSE_ROOT]),
            "browse_max_depth": (self.config or {}).get("browse_max_depth", 2),
            "discover_max_nodes": (self.config or {}).get("discover_max_nodes", 200),
        }
        if mode == "dry_run" or not self.client or isinstance(self.client, dict):
            summary.update({
                "endpoint_count": 0,
                "namespace_count": 0,
                "objects_children": 0,
                "namespaces_preview": [],
                "namespaces_preview_full": [],
                "endpoints_preview": [],
            })
            return summary
        namespaces = self._safe_get_namespaces()
        endpoints = self._safe_get_endpoints()
        matched_hints = [hint for hint in summary["namespace_hints"] if any(hint.lower() in ns.lower() for ns in namespaces)]
        summary.update({
            "endpoint_count": len(endpoints),
            "namespace_count": len(namespaces),
            "objects_children": self._safe_objects_children_count(),
            "namespaces_preview": namespaces[:10],
            "namespaces_preview_full": namespaces,
            "matched_namespace_hints": matched_hints,
            "endpoints_preview": endpoints[:5],
        })
        return summary

    def _supported_today(self, family: str) -> List[str]:
        base = [
            "Connect to an OPC UA endpoint exposed by a Schneider Electric EcoStruxure server/gateway/runtime",
            "Authenticate anonymously or with username/password where the remote endpoint allows it",
            "Optionally enable OPC UA security policies with certificate/private key material",
            "Read one or many node ids/tags with bounded retries and partial-result handling",
            "Browse/discover namespaces and object trees through generic OPC UA traversal",
        ]
        family_specific = {
            "machine_expert": "Best fit when EcoStruxure Machine Expert or Machine Expert runtimes expose OPC UA tags/variables northbound.",
            "power_operation": "Best fit when EcoStruxure Power Operation exposes operational/energy points through OPC UA.",
            "building_operation": "Best fit only when EcoStruxure Building Operation is already surfaced through an OPC UA-facing gateway/server.",
            "geo_scada": "Best fit when Geo SCADA / ClearSCADA namespaces are exposed through an OPC UA endpoint.",
            "power_monitoring_expert": "Best fit when PME data is made available through an OPC UA-facing layer.",
            "generic_opcua": "Fallback profile for any EcoStruxure deployment with a standards-compliant OPC UA endpoint.",
        }
        base.append(family_specific[family])
        return base

    def _out_of_scope(self) -> List[str]:
        return [
            "Family-specific REST/SOAP/Web Services/SmartConnector integrations not backed by OPC UA",
            "Engineering/project deployment actions, configuration writes, downloads or commissioning",
            "Product-specific historian/reporting APIs that require a different transport contract",
            "Anything requiring live Schneider licenses, servers, tags, credentials or certificate trust that does not exist locally",
        ]

    def _dry_run_discovery_items(self, family: str) -> List[Dict[str, Any]]:
        namespace = {
            "machine_expert": "ns=4;s=Application.GVL",
            "power_operation": "ns=2;s=Devices.MainBreaker",
            "building_operation": "ns=2;s=Buildings.HQ",
            "geo_scada": "ns=2;s=Areas.NorthStation",
            "power_monitoring_expert": "ns=2;s=PowerMeters.MainFeeder",
            "generic_opcua": "ns=2;s=EcoStruxure.Site",
        }[family]
        return [
            {"node_id": "i=85", "browse_name": "Objects", "display_name": "Objects", "node_class": "Object", "depth": 0, "parent_node_id": None},
            {"node_id": namespace, "browse_name": namespace.split('.')[-1], "display_name": namespace.split('.')[-1], "node_class": "Object", "depth": 1, "parent_node_id": "i=85"},
            {"node_id": f"{namespace}.Status", "browse_name": "Status", "display_name": "Status", "node_class": "Variable", "depth": 2, "parent_node_id": namespace},
            {"node_id": f"{namespace}.Value", "browse_name": "Value", "display_name": "Value", "node_class": "Variable", "depth": 2, "parent_node_id": namespace},
        ]

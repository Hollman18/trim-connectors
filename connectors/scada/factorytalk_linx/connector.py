from __future__ import annotations

from typing import Any, Dict, List

from connectors.ot.opcua.connector import OPCUAConnector


class FactoryTalkLinxConnector(OPCUAConnector):
    """FactoryTalk Linx connector scoped to northbound OPC UA exposure.

    Covered scope:
    - FactoryTalk Linx / FactoryTalk Linx Gateway deployments that expose an
      OPC UA server endpoint for northbound read/browse access.
    - Standard OPC UA connect/test/read/discover flows.
    - Rockwell-specific config aliases and explicit scope validation.

    Explicitly out of scope for this connector id:
    - Native FactoryTalk View object models.
    - Proprietary/admin-only Linx configuration APIs.
    - OPC DA/DCOM client integrations.
    - Writes/commands back into control systems.
    - Any Rockwell surface that is not the OPC UA endpoint.
    """

    connector_id = "factorytalk_linx"
    auth_type = "credentials"
    category = "scada"

    DEFAULT_PORT = 4840
    DEFAULT_PATH = ""

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        aliased = dict(config or {})

        alias_map = {
            "factorytalk_linx_endpoint": "endpoint",
            "linx_endpoint": "endpoint",
            "linx_gateway_endpoint": "endpoint",
            "factorytalk_linx_host": "host",
            "linx_host": "host",
            "linx_gateway_host": "host",
            "factorytalk_linx_port": "port",
            "linx_port": "port",
            "linx_gateway_port": "port",
            "factorytalk_linx_path": "path",
            "linx_path": "path",
            "linx_gateway_path": "path",
            "client_certificate_path": "certificate_path",
            "client_private_key_path": "private_key_path",
        }
        for source_key, target_key in alias_map.items():
            if aliased.get(target_key) in (None, "") and aliased.get(source_key) not in (None, ""):
                aliased[target_key] = aliased[source_key]

        family = str(
            aliased.get("factorytalk_linx_family")
            or aliased.get("product_family")
            or aliased.get("family")
            or "linx_gateway"
        ).strip().lower()
        normalized_family = self._normalize_family(family)
        if normalized_family not in {"linx", "linx_gateway"}:
            raise ValueError(
                "factorytalk_linx is implemented for FactoryTalk Linx / FactoryTalk Linx Gateway OPC UA scope only; "
                "supported family values are linx or linx_gateway"
            )

        surface = str(
            aliased.get("factorytalk_linx_surface")
            or aliased.get("surface")
            or aliased.get("protocol_surface")
            or "opcua"
        ).strip().lower()
        normalized_surface = self._normalize_surface(surface)
        if normalized_surface != "opcua":
            raise ValueError(
                "factorytalk_linx is implemented only for the northbound OPC UA surface; "
                "supported surface values are opcua, opc_ua, gateway_opcua, or linx_gateway_opcua"
            )

        aliased.setdefault("port", self.DEFAULT_PORT)
        aliased.setdefault("vendor", "rockwell_automation")
        aliased.setdefault("application_name", "trim-connectors-factorytalk-linx")
        aliased.setdefault("browse_root_node_ids", [self.DEFAULT_BROWSE_ROOT])
        aliased.setdefault("browse_max_depth", 2)
        aliased.setdefault("browse_max_children", 50)
        aliased.setdefault("discover_max_nodes", 200)
        aliased["factorytalk_linx_family"] = normalized_family
        aliased["factorytalk_linx_surface"] = normalized_surface
        aliased["covered_scope"] = "factorytalk_linx_opcua"
        return aliased

    def connect(self, config: dict) -> bool:
        try:
            prepared = self._normalize_config(config)
        except Exception:
            self.connected = False
            self.client = None
            self.config = {}
            return False

        ok = super().connect(prepared)
        if ok:
            self.config["factorytalk_linx_family"] = prepared["factorytalk_linx_family"]
            self.config["factorytalk_linx_surface"] = prepared["factorytalk_linx_surface"]
            self.config["covered_scope"] = prepared["covered_scope"]
            self.source(
                host=self.config.get("endpoint"),
                source_type="scada",
                vendor="rockwell_automation",
                extra={
                    "product": "factorytalk_linx",
                    "family": self.config.get("factorytalk_linx_family", "linx_gateway"),
                    "protocol": "opcua",
                    "integration": "northbound_opcua",
                    "surface": self.config.get("factorytalk_linx_surface", "opcua"),
                    "port": self.config.get("port", self.DEFAULT_PORT),
                    "security_mode": self.config.get("security_mode"),
                    "security_policy": self.config.get("security_policy"),
                },
            )
        return ok

    def discover(self) -> List[dict]:
        source = self._last_source or self.source(
            host=(self.config or {}).get("endpoint", "unknown"),
            source_type="scada",
            vendor="rockwell_automation",
            extra={
                "product": "factorytalk_linx",
                "family": (self.config or {}).get("factorytalk_linx_family", "linx_gateway"),
                "protocol": "opcua",
                "integration": "northbound_opcua",
                "surface": (self.config or {}).get("factorytalk_linx_surface", "opcua"),
            },
        )
        items = super().discover()
        if items:
            items[0] = {
                "type": "notes",
                "source": source,
                "integration": "factorytalk_linx_opcua",
                "transport": "OPC UA",
                "relation": [
                    "This connector intentionally covers FactoryTalk Linx only through its northbound OPC UA exposure, which is the most realistic and locally-testable integration surface for this repo.",
                    "FactoryTalk Linx may sit between Rockwell assets and upstream consumers, but this connector reads the exposed OPC UA namespace rather than proprietary project/admin internals.",
                    "REST/admin-only surfaces, DCOM/OPC DA paths, and writes/commands back to the control environment are explicitly out of scope.",
                ],
            }
        return items

    def _normalize_family(self, value: str) -> str:
        aliases = {
            "factorytalk_linx": "linx",
            "factorytalk linx": "linx",
            "ftlinx": "linx",
            "linx": "linx",
            "factorytalk_linx_gateway": "linx_gateway",
            "factorytalk linx gateway": "linx_gateway",
            "linx_gateway": "linx_gateway",
            "gateway": "linx_gateway",
        }
        normalized = value.replace("-", "_").replace("/", "_").strip().lower()
        return aliases.get(normalized, normalized)

    def _normalize_surface(self, value: str) -> str:
        aliases = {
            "opc ua": "opcua",
            "opc_ua": "opcua",
            "opcua": "opcua",
            "gateway_opcua": "opcua",
            "linx_gateway_opcua": "opcua",
            "northbound_opcua": "opcua",
        }
        normalized = value.replace("-", "_").replace("/", "_").strip().lower()
        return aliases.get(normalized, normalized)

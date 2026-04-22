from __future__ import annotations

from typing import Any, Dict, List

from connectors.scada.osisoft_pi.connector import OsisoftPiConnector


class RockwellFactoryTalkConnector(OsisoftPiConnector):
    """Rockwell FactoryTalk connector scoped to FactoryTalk Historian / PI Web API.

    Covered scope:
    - FactoryTalk Historian SE deployments that expose a PI Web API-compatible
      northbound endpoint.
    - Current and recorded value reads for historian-backed tags/attributes.
    - Discovery of data servers, asset servers, and optional search/query.

    Explicitly out of scope for this connector id:
    - FactoryTalk View SE/ME runtime object models.
    - FactoryTalk Linx direct browsing outside a historian/web API layer.
    - OPC DA/DCOM native clients.
    - AssetCentre, Batch, Metrics, or proprietary admin APIs.
    - Writes/commands back into control systems.
    """

    connector_id = "rockwell_factorytalk"
    auth_type = "credentials"
    category = "scada"

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        aliased = dict(config or {})

        alias_map = {
            "historian_base_url": "base_url",
            "pi_web_api_base_url": "base_url",
            "factorytalk_base_url": "base_url",
            "historian_host": "host",
            "pi_web_api_host": "host",
            "factorytalk_host": "host",
            "historian_web_api_path": "web_api_path",
            "piwebapi_path": "web_api_path",
            "factorytalk_web_api_path": "web_api_path",
        }
        for source_key, target_key in alias_map.items():
            if aliased.get(target_key) in (None, "") and aliased.get(source_key) not in (None, ""):
                aliased[target_key] = aliased[source_key]

        family = str(
            aliased.get("factorytalk_family")
            or aliased.get("product_family")
            or aliased.get("family")
            or "historian_se"
        ).strip().lower()
        normalized_family = self._normalize_family(family)
        if normalized_family not in {"historian_se", "historian"}:
            raise ValueError(
                "rockwell_factorytalk is implemented for FactoryTalk Historian SE / PI Web API scope only; "
                "supported family values are historian_se or historian"
            )
        aliased["factorytalk_family"] = normalized_family
        aliased.setdefault("web_api_path", "/piwebapi")
        aliased.setdefault("discover_preview_limit", 25)
        aliased.setdefault("discover_search_max_count", 25)
        aliased.setdefault("user_agent", "trim-connectors-rockwell-factorytalk/1.0")

        normalized = super()._normalize_config(aliased)
        normalized["factorytalk_family"] = normalized_family
        normalized["covered_scope"] = "factorytalk_historian_piwebapi"
        return normalized

    def connect(self, config: dict) -> bool:
        ok = super().connect(config)
        if ok:
            self.source(
                host=self.config.get("base_url"),
                source_type="scada",
                vendor="rockwell_automation",
                extra={
                    "product": "factorytalk_historian",
                    "family": self.config.get("factorytalk_family", "historian_se"),
                    "integration": "pi_web_api_compatible",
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
        metadata["factorytalk_scope"] = {
            "family": self.config.get("factorytalk_family", "historian_se"),
            "covered_scope": self.config.get("covered_scope", "factorytalk_historian_piwebapi"),
            "native_portfolio_out_of_scope": ["view", "linx", "assetcentre", "batch", "metrics"],
        }
        payload["data"]["metadata"] = metadata
        records = list(payload.get("data", {}).get("records") or [])
        if records:
            record = dict(records[0])
            record["factorytalk_family"] = self.config.get("factorytalk_family", "historian_se")
            record["covered_scope"] = self.config.get("covered_scope", "factorytalk_historian_piwebapi")
            records[0] = record
            payload["data"]["records"] = records
        return payload

    def discover(self) -> List[dict]:
        source = self._last_source or self.source(
            host=self.config.get("base_url", "unknown"),
            source_type="scada",
            vendor="rockwell_automation",
            extra={
                "product": "factorytalk_historian",
                "family": self.config.get("factorytalk_family", "historian_se"),
                "integration": "pi_web_api_compatible",
            },
        )
        items = super().discover()
        if items:
            items[0] = {
                "type": "notes",
                "source": source,
                "integration": "factorytalk_historian_piwebapi",
                "relation": [
                    "This connector intentionally covers the FactoryTalk Historian SE family through its PI Web API-compatible northbound layer.",
                    "FactoryTalk is a broad Rockwell portfolio; View/Linx/AssetCentre native APIs are not claimed here and should be separate connectors or transports.",
                    "Current values use streams/streamsets value endpoints, historical values use recorded endpoints, and discovery enumerates historian/data-asset servers when exposed by the web API layer.",
                ],
            }
        items.append({
            "type": "factorytalk_scope",
            "source": source,
            "family": self.config.get("factorytalk_family", "historian_se"),
            "covered_scope": self.config.get("covered_scope", "factorytalk_historian_piwebapi"),
            "out_of_scope": ["factorytalk_view", "factorytalk_linx_direct", "assetcentre", "batch", "metrics"],
        })
        return items

    def _normalize_family(self, value: str) -> str:
        aliases = {
            "factorytalk_historian": "historian_se",
            "factorytalk historian": "historian_se",
            "historian se": "historian_se",
            "factorytalk_historian_se": "historian_se",
            "ft_historian": "historian_se",
            "historian": "historian",
        }
        normalized = value.replace("-", "_").replace("/", "_").strip().lower()
        return aliases.get(normalized, normalized)

    def _scope_metadata(self) -> Dict[str, Any]:
        scope = super()._scope_metadata()
        scope.update({
            "integration": "factorytalk_historian_piwebapi",
            "product": "factorytalk_historian",
            "family": self.config.get("factorytalk_family", "historian_se"),
            "covered_scope": self.config.get("covered_scope", "factorytalk_historian_piwebapi"),
        })
        return scope

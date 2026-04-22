from __future__ import annotations

from typing import Any, Dict, List

from connectors.scada.ignition.connector import IgnitionConnector


class IgnitionTagHistorianConnector(IgnitionConnector):
    """Historian-focused alias of the generic Ignition HTTP/Web Dev connector.

    Covered integration surface:
    - Ignition gateways exposing Web Dev or another custom HTTP endpoint.
    - Current reads via wrapped system.tag.readBlocking.
    - Discovery via wrapped system.tag.browse.
    - Historian reads via wrapped system.tag.queryTagHistory.

    Explicitly not covered directly:
    - Native in-process Ignition module SDK integrations.
    - Direct JDBC queries against Ignition's historian database schema.
    - SQL Bridge/transaction group authoring or gateway administration APIs.
    """

    connector_id = "ignition_tag_historian"

    def read(self, query: dict) -> dict:
        payload = super().read(query)
        payload["source"] = self._historian_source(payload.get("source"))
        metadata = ((payload.get("data") or {}).get("metadata") or {})
        metadata.setdefault("historian_mode", True)
        metadata.setdefault("history_endpoint", (self.client or {}).get("history_url") if isinstance(self.client, dict) else self.config.get("history_url"))
        metadata.setdefault("browse_endpoint", (self.client or {}).get("browse_url") if isinstance(self.client, dict) else self.config.get("browse_url"))
        return payload

    def test(self) -> dict:
        payload = super().test()
        payload["source"] = self._historian_source(payload.get("source"))
        metadata = ((payload.get("data") or {}).get("metadata") or {})
        metadata.setdefault("historian_mode", True)
        metadata.setdefault("history_endpoint", (self.client or {}).get("history_url") if isinstance(self.client, dict) else self.config.get("history_url"))
        return payload

    def discover(self) -> list:
        items = super().discover()
        source = self._historian_source(None)
        notes: Dict[str, Any] = {
            "type": "notes",
            "source": source,
            "integration": "ignition_tag_historian_webdev",
            "relation": [
                "This alias narrows the generic Ignition HTTP connector to historian-oriented wrappers around system.tag.queryTagHistory.",
                "The preferred runtime-facing contract is still external HTTP/Web Dev, not direct in-process SDK calls.",
                "Remaining uncertainty is environmental only: a real gateway, published wrappers, real auth and real historian provider/tag coverage.",
            ],
        }
        if not any(isinstance(item, dict) and item.get("type") == "notes" and item.get("integration") == notes["integration"] for item in items):
            items.insert(0, notes)
        for item in items:
            if isinstance(item, dict):
                item["source"] = self._historian_source(item.get("source"))
                if item.get("type") == "configuration":
                    item.setdefault("product", "ignition_tag_historian")
                    item.setdefault("historian_mode", True)
                if item.get("type") == "dry_run":
                    item.setdefault("examples", [
                        {"operation": "history", "paths": ["[default]Plant/Line1/Speed"], "range_hours": 1},
                        {"operation": "current", "paths": ["[default]Plant/Line1/Speed"]},
                    ])
        return items

    def _historian_source(self, source: Dict[str, Any] | None) -> Dict[str, Any]:
        out = dict(source or self._last_source or {})
        out.setdefault("host", self.config.get("base_url") or out.get("host") or "unknown")
        out.setdefault("type", "scada")
        out["vendor"] = "inductive_automation"
        out["product"] = "ignition_tag_historian"
        out["transport"] = self.config.get("integration_mode", "webdev")
        if self.config.get("project"):
            out.setdefault("project", self.config.get("project"))
        return out

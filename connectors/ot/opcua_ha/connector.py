from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from connectors.ot.opcua.connector import OPCUAConnector
from core.auth_manager import AuthManager
from core.errors import ConfigError, DiscoverError, TransientConnectionError
from core.logging import log_event
from core.retry import is_transient_exception


class OPCUAHAConnector(OPCUAConnector):
    connector_id = "opcua_ha"

    def __init__(self) -> None:
        super().__init__()
        self.ha_config: Dict[str, Any] = {}
        self.endpoint_candidates: List[Dict[str, Any]] = []
        self.active_endpoint_index: Optional[int] = None
        self.failover_events: List[Dict[str, Any]] = []

    def connect(self, config: dict) -> bool:
        self.disconnect()
        prepared = dict(config or {})
        try:
            resolved = AuthManager.resolve_config(prepared)
            self.ha_config = self._prepare_ha_config(resolved)
            self.endpoint_candidates = self.ha_config["endpoints"]
            if self.ha_config["dry_run"]:
                candidate = self.endpoint_candidates[0]
                connect_config = self._candidate_to_connect_config(candidate)
                connected = super().connect(connect_config)
                if connected:
                    self.active_endpoint_index = 0
                    self._update_ha_runtime_state(candidate, selected_by="dry_run")
                return connected

            for index, candidate in enumerate(self.endpoint_candidates):
                connect_config = self._candidate_to_connect_config(candidate)
                if super().connect(connect_config):
                    self.active_endpoint_index = index
                    self._update_ha_runtime_state(candidate, selected_by="connect")
                    log_event(
                        "info",
                        "opcua_ha.connect.success",
                        connector=self.connector_id,
                        endpoint=candidate["endpoint"],
                        endpoint_name=candidate.get("name"),
                        priority=candidate.get("priority"),
                        failover_order=index,
                    )
                    return True
                self.failover_events.append({
                    "timestamp": self.now_iso(),
                    "reason": "connect_failed",
                    "from_endpoint": candidate["endpoint"],
                    "from_name": candidate.get("name"),
                })

            log_event(
                "error",
                "opcua_ha.connect.failed",
                connector=self.connector_id,
                attempted_endpoints=[item["endpoint"] for item in self.endpoint_candidates],
            )
            return False
        except Exception as exc:
            log_event("error", "opcua_ha.connect.failed", connector=self.connector_id, error=str(exc), config=self._sanitize_config(config))
            self.disconnect()
            return False

    def disconnect(self) -> None:
        super().disconnect()
        self.active_endpoint_index = None

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="generic", extra={"protocol": "opcua", "ha": True})
        effective_query = dict(query or {})
        if effective_query.get("dry_run"):
            payload = super().read(effective_query)
            self._inject_ha_metadata(payload)
            return payload
        try:
            payload = self._call_with_failover("read", lambda: super(OPCUAHAConnector, self).read(effective_query))
            self._inject_ha_metadata(payload)
            return payload
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="plc", vendor="generic", extra={"protocol": "opcua", "ha": True})
        try:
            payload = self._call_with_failover("test", lambda: super(OPCUAHAConnector, self).test())
            self._inject_ha_metadata(payload)
            return payload
        except Exception as exc:
            error_payload = self._error_payload(exc)
            return self.fail(source, error_payload["message"], time.time() - start, code=error_payload["code"], details=error_payload["details"])

    def discover(self) -> list:
        try:
            items = self._call_with_failover("discover", lambda: super(OPCUAHAConnector, self).discover())
            if items and isinstance(items, list):
                for item in items:
                    metadata = item.setdefault("metadata", {}) if isinstance(item, dict) else None
                    if isinstance(metadata, dict):
                        metadata.update(self._ha_metadata())
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _prepare_ha_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        dry_run = self._coerce_bool(config.get("dry_run", False), field="dry_run")
        endpoint_mode = str(config.get("failover_mode", "priority")).strip().lower()
        if endpoint_mode not in {"priority", "ordered"}:
            raise ConfigError("failover_mode must be priority or ordered")

        retry_on_read_failover = self._coerce_bool(config.get("retry_read_with_failover", True), field="retry_read_with_failover")
        endpoints = self._normalize_endpoints(config)
        return {
            **config,
            "endpoints": endpoints,
            "dry_run": dry_run,
            "failover_mode": endpoint_mode,
            "retry_read_with_failover": retry_on_read_failover,
            "prefer_primary_on_reconnect": self._coerce_bool(config.get("prefer_primary_on_reconnect", False), field="prefer_primary_on_reconnect"),
        }

    def _normalize_endpoints(self, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw_endpoints = config.get("endpoints")
        if isinstance(raw_endpoints, str):
            try:
                raw_endpoints = json.loads(raw_endpoints)
            except json.JSONDecodeError as exc:
                raise ConfigError("endpoints must be a list or JSON array string") from exc

        candidates: List[Any] = []
        if raw_endpoints not in (None, ""):
            if not isinstance(raw_endpoints, list) or not raw_endpoints:
                raise ConfigError("endpoints must be a non-empty list")
            candidates.extend(raw_endpoints)
        elif config.get("endpoint") or config.get("host"):
            candidates.append({
                "endpoint": config.get("endpoint"),
                "host": config.get("host"),
                "port": config.get("port", self.DEFAULT_PORT),
                "path": config.get("path", self.DEFAULT_PATH),
                "name": config.get("name", "primary"),
                "priority": config.get("priority", 1),
            })
        else:
            primary = config.get("primary_endpoint")
            secondary = config.get("secondary_endpoints") or []
            if isinstance(secondary, str):
                try:
                    secondary = json.loads(secondary)
                except json.JSONDecodeError as exc:
                    raise ConfigError("secondary_endpoints must be a list or JSON array string") from exc
            if primary not in (None, ""):
                candidates.append(primary)
            candidates.extend(secondary)

        if not candidates:
            raise ConfigError("Provide endpoints or primary_endpoint/secondary_endpoints")

        normalized: List[Dict[str, Any]] = []
        for index, candidate in enumerate(candidates):
            if isinstance(candidate, str):
                entry = {"endpoint": candidate}
            elif isinstance(candidate, dict):
                entry = dict(candidate)
            else:
                raise ConfigError("Each endpoint candidate must be a string or object")
            enabled = self._coerce_bool(entry.get("enabled", True), field=f"endpoints[{index}].enabled")
            if not enabled:
                continue
            priority = self._coerce_int(entry.get("priority", index + 1), field=f"endpoints[{index}].priority", minimum=1)
            connect_config = dict(config)
            connect_config.update(entry)
            endpoint = self._resolve_endpoint(connect_config)
            normalized.append({
                "endpoint": endpoint,
                "host": entry.get("host") or self._host_from_endpoint(endpoint),
                "port": self._coerce_int(connect_config.get("port", self.DEFAULT_PORT), field=f"endpoints[{index}].port", minimum=1),
                "path": str(connect_config.get("path", self.DEFAULT_PATH) or ""),
                "name": str(entry.get("name") or f"endpoint_{index + 1}"),
                "priority": priority,
                "order": index,
                "cooldown_seconds": self._coerce_float(entry.get("cooldown_seconds", 0), field=f"endpoints[{index}].cooldown_seconds", minimum=0.0),
            })
        if not normalized:
            raise ConfigError("At least one enabled endpoint is required")
        normalized.sort(key=lambda item: (item["priority"], item["order"]))
        return normalized

    def _candidate_to_connect_config(self, candidate: Dict[str, Any]) -> Dict[str, Any]:
        config = dict(self.ha_config or {})
        config.update({
            "endpoint": candidate["endpoint"],
            "host": candidate["host"],
            "port": candidate["port"],
            "path": candidate.get("path", self.DEFAULT_PATH),
            "dry_run": self.ha_config.get("dry_run", False),
        })
        return config

    def _active_candidate(self) -> Optional[Dict[str, Any]]:
        if self.active_endpoint_index is None:
            return None
        if self.active_endpoint_index < 0 or self.active_endpoint_index >= len(self.endpoint_candidates):
            return None
        return self.endpoint_candidates[self.active_endpoint_index]

    def _ha_metadata(self) -> Dict[str, Any]:
        active = self._active_candidate()
        return {
            "ha_mode": "client_failover_priority",
            "ha_enabled": True,
            "active_endpoint": active["endpoint"] if active else None,
            "active_endpoint_name": active.get("name") if active else None,
            "active_endpoint_priority": active.get("priority") if active else None,
            "configured_endpoints": len(self.endpoint_candidates),
            "failover_count": len(self.failover_events),
        }

    def _inject_ha_metadata(self, payload: Dict[str, Any]) -> None:
        if not isinstance(payload, dict):
            return
        payload.setdefault("source", {})
        payload["source"]["ha"] = True
        payload["source"]["protocol"] = "opcua"
        if self._active_candidate():
            payload["source"]["host"] = self._active_candidate()["host"]
        metadata = payload.setdefault("data", {}).setdefault("metadata", {})
        metadata.update(self._ha_metadata())

    def _update_ha_runtime_state(self, candidate: Dict[str, Any], *, selected_by: str) -> None:
        self.config["ha_enabled"] = True
        self.config["ha_mode"] = "client_failover_priority"
        self.config["configured_endpoints"] = [item["endpoint"] for item in self.endpoint_candidates]
        self.config["active_endpoint_name"] = candidate.get("name")
        self.config["active_endpoint_priority"] = candidate.get("priority")
        self.config["selected_by"] = selected_by
        self._last_source = self.source(
            host=candidate["host"],
            source_type="plc",
            vendor=str(self.ha_config.get("vendor") or "generic"),
            extra={
                "protocol": "opcua",
                "ha": True,
                "endpoint": candidate["endpoint"],
                "port": candidate["port"],
                "security_mode": self.config.get("security_mode"),
                "security_policy": self.config.get("security_policy"),
            },
        )

    def _reconnect(self) -> None:
        current = self._active_candidate()
        current_index = self.active_endpoint_index if self.active_endpoint_index is not None else -1
        if current is None:
            super()._reconnect()
            return

        candidate_indexes = list(range(current_index + 1, len(self.endpoint_candidates)))
        if self.ha_config.get("prefer_primary_on_reconnect") and current_index > 0:
            candidate_indexes = [0] + [idx for idx in candidate_indexes if idx != 0]

        for next_index in candidate_indexes:
            candidate = self.endpoint_candidates[next_index]
            if super().connect(self._candidate_to_connect_config(candidate)):
                self.active_endpoint_index = next_index
                self.failover_events.append({
                    "timestamp": self.now_iso(),
                    "reason": "reconnect_failedover",
                    "from_endpoint": current["endpoint"],
                    "to_endpoint": candidate["endpoint"],
                    "to_name": candidate.get("name"),
                })
                self._update_ha_runtime_state(candidate, selected_by="reconnect_failover")
                log_event(
                    "warning",
                    "opcua_ha.reconnect.failover",
                    connector=self.connector_id,
                    from_endpoint=current["endpoint"],
                    to_endpoint=candidate["endpoint"],
                )
                return

        if super().connect(self._candidate_to_connect_config(current)):
            self._update_ha_runtime_state(current, selected_by="reconnect_same_endpoint")
            return
        raise TransientConnectionError("Reconnection to all configured OPC UA HA endpoints failed", details={"attempted_endpoints": [item["endpoint"] for item in self.endpoint_candidates]})

    def _call_with_failover(self, operation: str, fn):
        try:
            return fn()
        except Exception as exc:
            if not self._should_failover(exc, operation):
                raise
            if not self._failover_from_exception(operation, exc):
                raise
            return fn()

    def _should_failover(self, exc: Exception, operation: str) -> bool:
        if self.ha_config.get("dry_run"):
            return False
        if operation == "read" and not self.ha_config.get("retry_read_with_failover", True):
            return False
        return is_transient_exception(exc) or isinstance(exc, TransientConnectionError)

    def _failover_from_exception(self, operation: str, exc: Exception) -> bool:
        current = self._active_candidate()
        current_index = self.active_endpoint_index if self.active_endpoint_index is not None else -1
        for next_index in range(current_index + 1, len(self.endpoint_candidates)):
            candidate = self.endpoint_candidates[next_index]
            connect_config = self._candidate_to_connect_config(candidate)
            if super().connect(connect_config):
                self.active_endpoint_index = next_index
                self.failover_events.append({
                    "timestamp": self.now_iso(),
                    "reason": f"{operation}_failed",
                    "error": str(exc),
                    "from_endpoint": current["endpoint"] if current else None,
                    "to_endpoint": candidate["endpoint"],
                    "to_name": candidate.get("name"),
                })
                self._update_ha_runtime_state(candidate, selected_by="failover")
                log_event(
                    "warning",
                    "opcua_ha.failover.success",
                    connector=self.connector_id,
                    operation=operation,
                    from_endpoint=current["endpoint"] if current else None,
                    to_endpoint=candidate["endpoint"],
                    error=str(exc),
                )
                return True
        log_event(
            "error",
            "opcua_ha.failover.exhausted",
            connector=self.connector_id,
            operation=operation,
            error=str(exc),
            current_endpoint=current["endpoint"] if current else None,
        )
        return False

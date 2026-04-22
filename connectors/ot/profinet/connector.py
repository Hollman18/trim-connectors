from __future__ import annotations

import json
import time
from typing import Any, Dict, List

from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError
from core.logging import log_event

from connectors.ot.modbus_tcp.connector import ModbusTCPConnector
from connectors.ot.opcua.connector import OPCUAConnector


PROTOCOL_ALIASES = {
    "opcua": "opcua",
    "opc_ua": "opcua",
    "opc-ua": "opcua",
    "modbus": "modbus_tcp",
    "modbus_tcp": "modbus_tcp",
    "modbus-tcp": "modbus_tcp",
}

DOMAIN_ALIASES = {
    "telemetry": "raw",
    "gateway": "raw",
    "operations": "production",
}

ALLOWED_DOMAINS = {"production", "maintenance", "energy", "quality", "raw"}


class ProfinetConnector(BaseConnector):
    connector_id = "profinet"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 15
    max_retries = 2

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}
        self._delegate: BaseConnector | None = None
        self._delegate_protocol: str | None = None

    def connect(self, config: dict) -> bool:
        try:
            self.disconnect()
            resolved = self.resolve_config(dict(config or {}))
            validated = self._validate_config(resolved)
            self.timeout_seconds = int(validated["timeout_seconds"])
            self.retry_policy.max_retries = int(validated["max_retries"])
            self.retry_policy.total_time_budget_seconds = float(validated["retry_total_time_budget_seconds"])
            self.retry_policy.base_delay_seconds = float(validated["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(validated["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(validated["retry_max_delay_seconds"])

            delegate = self._build_delegate(validated)
            delegate_config = self._build_delegate_config(validated)
            connected = delegate.connect(delegate_config)
            if not connected:
                raise ConfigError("delegate connector failed to connect")

            self.config = validated
            self._delegate = delegate
            self._delegate_protocol = validated["gateway_protocol"]
            self.connected = True
            self.client = delegate.client
            self.source(
                host=validated["host"],
                source_type="gateway",
                vendor=validated["vendor"],
                extra={
                    "protocol": "profinet",
                    "gateway_protocol": validated["gateway_protocol"],
                    "gateway_family": validated["gateway_family"],
                    "port": validated["port"],
                    "profinet_network": validated.get("profinet_network"),
                    "device_alias": validated.get("device_alias"),
                    "station_name": validated.get("station_name"),
                },
            )
            log_event(
                "info",
                "profinet.connect.success",
                connector=self.connector_id,
                protocol=validated["gateway_protocol"],
                host=validated["host"],
                port=validated["port"],
                vendor=validated["vendor"],
                gateway_family=validated["gateway_family"],
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "profinet.connect.failed",
                connector=self.connector_id,
                error=str(exc),
                config=self._sanitize_config(config or {}),
            )
            self.disconnect()
            return False

    def disconnect(self) -> None:
        if self._delegate and hasattr(self._delegate, "disconnect"):
            try:
                self._delegate.disconnect()
            except Exception:
                pass
        self._delegate = None
        self._delegate_protocol = None
        self.config = {}
        super().disconnect()

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="gateway", vendor="generic", extra={"protocol": "profinet"})
        try:
            delegate = self._require_delegate()
            payload = delegate.test()
            return self._augment_payload(
                payload,
                source=source,
                elapsed_seconds=time.time() - start,
                metadata_extra={
                    "access_path": "gateway_northbound",
                    "profinet_access": "indirect",
                    "gateway_protocol": self._delegate_protocol,
                    "gateway_family": self.config.get("gateway_family"),
                    "mapping_mode": self.config.get("mapping_mode"),
                    "native_profinet": False,
                    "profile_count": len(self.config.get("profiles", {})),
                    "topology": self._topology_summary(),
                    "addressing": self._addressing_summary(),
                    "preflight_summary": self._preflight_summary("dry_run" if self.config.get("dry_run") else "live"),
                    "delegate_trace": self._delegate_trace(),
                },
            )
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "connection_error"))

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="gateway", vendor="generic", extra={"protocol": "profinet"})
        try:
            delegate = self._require_delegate()
            effective_query = self._apply_profile(dict(query or {}))
            if "dry_run" not in effective_query and self.config.get("dry_run"):
                effective_query["dry_run"] = True
            payload = delegate.read(effective_query)
            record_count = len(((payload or {}).get("data") or {}).get("records") or [])
            return self._augment_payload(
                payload,
                source=source,
                elapsed_seconds=time.time() - start,
                metadata_extra={
                    "access_path": "gateway_northbound",
                    "profinet_access": "indirect",
                    "gateway_protocol": self._delegate_protocol,
                    "gateway_family": self.config.get("gateway_family"),
                    "gateway_mapping_mode": self.config.get("mapping_mode"),
                    "native_profinet": False,
                    "record_count": record_count,
                    "profile_count": len(self.config.get("profiles", {})),
                    "topology": self._topology_summary(),
                    "addressing": self._addressing_summary(),
                    "query_trace": self._query_trace(effective_query),
                    "preflight_summary": self._preflight_summary("dry_run" if effective_query.get("dry_run") else "live"),
                    "delegate_trace": self._delegate_trace(),
                },
            )
        except Exception as exc:
            code = getattr(exc, "code", "read_error")
            details = getattr(exc, "details", {}) if hasattr(exc, "details") else {}
            log_event("error", "profinet.read.failed", connector=self.connector_id, error=str(exc), query=query, source=source)
            return self.fail(source, str(exc), time.time() - start, code=code, details=details)

    def discover(self) -> List[dict]:
        source = self._last_source or self.source(source_type="gateway", vendor="generic", extra={"protocol": "profinet"})
        prefix = {
            "connector": self.connector_id,
            "access_path": "gateway_northbound",
            "profinet_access": "indirect",
            "gateway_protocol": self._delegate_protocol or self.config.get("gateway_protocol"),
            "gateway_family": self.config.get("gateway_family"),
            "native_profinet": False,
            "topology": self._topology_summary(),
            "addressing": self._addressing_summary(),
        }
        items: List[dict] = [
            {
                **prefix,
                "type": "notes",
                "relation": [
                    "This connector intentionally models PROFINET access through a gateway northbound surface rather than claiming a native PROFINET IO controller stack.",
                    "Recommended northbound path is OPC UA for richer browse semantics; Modbus TCP remains supported for register-mapped gateways.",
                    "Real validation still depends on the gateway model, exported tags/registers, actual PROFINET process image mapping and plant reachability.",
                ],
            },
            {
                **prefix,
                "type": "preflight",
                "summary": self._preflight_summary("dry_run" if self.config.get("dry_run") else "live"),
            },
            {
                **prefix,
                "type": "limitations",
                "items": [
                    "No claim of universal native PROFINET IO communication from Python.",
                    "No automatic semantic import of arbitrary GSDML models into this runtime.",
                    "Discovery quality depends on what the gateway exposes northbound, not on direct DCP/RT/IRT field introspection.",
                ],
            },
        ]
        if self.config:
            items.append(
                {
                    **prefix,
                    "type": "configuration",
                    "host": self.config.get("host"),
                    "port": self.config.get("port"),
                    "vendor": self.config.get("vendor"),
                    "gateway_protocol": self.config.get("gateway_protocol"),
                    "mapping_mode": self.config.get("mapping_mode"),
                    "profinet_network": self.config.get("profinet_network"),
                    "device_alias": self.config.get("device_alias"),
                    "station_name": self.config.get("station_name"),
                    "rack": self.config.get("rack"),
                    "slot": self.config.get("slot"),
                }
            )
        if self.config.get("profiles"):
            items.append(
                {
                    **prefix,
                    "type": "profiles",
                    "count": len(self.config["profiles"]),
                    "profiles": [self._profile_summary(name, profile) for name, profile in self.config["profiles"].items()],
                }
            )
        if not self.connected or not self._delegate:
            return items
        try:
            delegate_items = self._delegate.discover()
            for item in delegate_items:
                if isinstance(item, dict):
                    merged = dict(prefix)
                    merged.update(item)
                    items.append(merged)
                else:
                    items.append({**prefix, "value": item})
            return items
        except Exception as exc:
            raise DiscoverError(str(exc))

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        protocol_raw = str(config.get("gateway_protocol") or config.get("protocol") or "opcua").strip().lower()
        protocol = PROTOCOL_ALIASES.get(protocol_raw)
        if not protocol:
            raise ConfigError("gateway_protocol must be one of: opcua, modbus_tcp")

        host = self._optional_string(config.get("host"))
        endpoint = self._optional_string(config.get("endpoint"))
        if not host and endpoint and endpoint.startswith("opc.tcp://"):
            host_port = endpoint.split("opc.tcp://", 1)[1].split("/", 1)[0]
            host = host_port.split(":", 1)[0]
        if not host:
            raise ConfigError("host is required")

        default_port = 4840 if protocol == "opcua" else 502
        port = self._coerce_int(config.get("port", default_port), field="port", minimum=1, maximum=65535)
        timeout_seconds = self._coerce_float(config.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        max_retries = self._coerce_int(config.get("max_retries", self.max_retries), field="max_retries", minimum=0, maximum=10)
        retry_budget = self._coerce_float(config.get("retry_total_time_budget_seconds", max(timeout_seconds, 2.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        retry_base_delay_seconds = self._coerce_float(config.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        retry_backoff_multiplier = self._coerce_float(config.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        retry_max_delay_seconds = self._coerce_float(config.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)

        profiles = self._normalize_profiles(config.get("profiles"))
        mapping_mode_default = "opcua_nodes" if protocol == "opcua" else "modbus_registers"
        mapping_mode = str(config.get("mapping_mode") or mapping_mode_default).strip().lower()
        if protocol == "opcua" and mapping_mode not in {"opcua_nodes", "opcua_browse"}:
            raise ConfigError("mapping_mode must be opcua_nodes or opcua_browse when gateway_protocol=opcua")
        if protocol == "modbus_tcp" and mapping_mode not in {"modbus_registers", "modbus_points"}:
            raise ConfigError("mapping_mode must be modbus_registers or modbus_points when gateway_protocol=modbus_tcp")

        rack = self._coerce_optional_int(config.get("rack"), field="rack", minimum=0, maximum=255)
        slot = self._coerce_optional_int(config.get("slot"), field="slot", minimum=0, maximum=255)
        if protocol == "modbus_tcp":
            self._coerce_int(config.get("unit", 1), field="unit", minimum=0, maximum=255)
        domain_hint = self._normalize_domain(config.get("domain_hint", "raw"))

        validated = dict(config)
        validated.update(
            {
                "gateway_protocol": protocol,
                "host": host,
                "port": port,
                "timeout_seconds": timeout_seconds,
                "max_retries": max_retries,
                "retry_total_time_budget_seconds": retry_budget,
                "retry_base_delay_seconds": retry_base_delay_seconds,
                "retry_backoff_multiplier": retry_backoff_multiplier,
                "retry_max_delay_seconds": retry_max_delay_seconds,
                "vendor": str(config.get("vendor") or "generic"),
                "gateway_family": str(config.get("gateway_family") or "generic_profinet_gateway"),
                "mapping_mode": mapping_mode,
                "dry_run": self._coerce_bool(config.get("dry_run", False), field="dry_run"),
                "profiles": profiles,
                "profinet_network": self._optional_string(config.get("profinet_network")),
                "device_alias": self._optional_string(config.get("device_alias")),
                "station_name": self._optional_string(config.get("station_name")),
                "controller_name": self._optional_string(config.get("controller_name")),
                "rack": rack,
                "slot": slot,
                "path": self._optional_string(config.get("path")) or "",
                "domain_hint": domain_hint,
            }
        )
        return validated

    def _build_delegate(self, validated: Dict[str, Any]) -> BaseConnector:
        if validated["gateway_protocol"] == "opcua":
            return OPCUAConnector()
        if validated["gateway_protocol"] == "modbus_tcp":
            return ModbusTCPConnector()
        raise ConfigError(f"Unsupported gateway_protocol: {validated['gateway_protocol']}")

    def _build_delegate_config(self, validated: Dict[str, Any]) -> Dict[str, Any]:
        base = dict(validated)
        base.pop("gateway_protocol", None)
        base.pop("gateway_family", None)
        base.pop("mapping_mode", None)
        base.pop("profinet_network", None)
        base.pop("controller_name", None)
        base.pop("station_name", None)
        base.pop("rack", None)
        base.pop("slot", None)
        base.pop("domain_hint", None)
        base["source_type"] = "gateway"
        if validated["gateway_protocol"] == "opcua":
            if not base.get("endpoint"):
                path = str(base.get("path") or "")
                if path and not path.startswith("/"):
                    path = "/" + path
                base["endpoint"] = f"opc.tcp://{validated['host']}:{validated['port']}{path}"
            return base
        base.setdefault("unit", int(validated.get("unit", 1)))
        base.setdefault("address_base", validated.get("address_base", "zero"))
        return base

    def _require_delegate(self) -> BaseConnector:
        if not self.connected or not self._delegate:
            raise ConfigError("Connector is not connected")
        return self._delegate

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            return effective
        profiles = self.config.get("profiles", {}) if self.config else {}
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        return merged

    def _augment_payload(self, payload: dict, *, source: Dict[str, Any], elapsed_seconds: float, metadata_extra: Dict[str, Any]) -> dict:
        out = dict(payload or {})
        out["connector"] = self.connector_id
        out["source"] = dict(source)
        out["elapsed_seconds"] = round(float(elapsed_seconds), 3)
        data = dict(out.get("data") or {})
        metadata = dict(data.get("metadata") or {})
        metadata.update(metadata_extra)
        data["metadata"] = metadata
        data["domain"] = self._normalize_domain(data.get("domain") or self.config.get("domain_hint") or "raw")
        out["data"] = data
        return out

    def _normalize_domain(self, domain: Any) -> str:
        value = str(domain or "raw").strip().lower()
        if value in ALLOWED_DOMAINS:
            return value
        return DOMAIN_ALIASES.get(value, "raw")

    def _normalize_profiles(self, profiles: Any) -> Dict[str, Dict[str, Any]]:
        if profiles in (None, "", {}):
            return {}
        if isinstance(profiles, str):
            try:
                profiles = json.loads(profiles)
            except json.JSONDecodeError as exc:
                raise ConfigError("profiles must be an object keyed by profile name") from exc
        if not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")
        normalized: Dict[str, Dict[str, Any]] = {}
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            normalized[str(name)] = dict(profile)
        return normalized

    def _profile_summary(self, name: str, profile: Dict[str, Any]) -> Dict[str, Any]:
        summary: Dict[str, Any] = {
            "name": name,
            "query_keys": sorted([key for key in profile.keys() if key not in {"password", "token", "api_key"}]),
        }
        if isinstance(profile.get("node_ids"), list):
            summary["node_count"] = len(profile.get("node_ids") or [])
        if isinstance(profile.get("points"), list):
            summary["point_count"] = len(profile.get("points") or [])
        if profile.get("domain") is not None:
            summary["domain"] = self._normalize_domain(profile.get("domain"))
        return summary

    def _preflight_summary(self, mode: str) -> Dict[str, Any]:
        return {
            "mode": mode,
            "executed": True,
            "connected": bool(self.connected and self._delegate) if mode == "live" else bool(self.config.get("dry_run", False)),
            "gateway_protocol": self.config.get("gateway_protocol"),
            "host": self.config.get("host"),
            "port": self.config.get("port"),
            "gateway_family": self.config.get("gateway_family"),
            "mapping_mode": self.config.get("mapping_mode"),
            "profile_count": len(self.config.get("profiles", {})),
            "profiles_preview": [self._profile_summary(name, profile) for name, profile in list(self.config.get("profiles", {}).items())[:5]],
            "limitations": [
                "Access is through a gateway northbound interface, not native PROFINET IO wire communication.",
                "Real validation still depends on the gateway export model and actual PROFINET-side mapping.",
            ],
        }

    def _delegate_trace(self) -> Dict[str, Any]:
        return {
            "delegate_connector": "opcua" if self._delegate_protocol == "opcua" else "modbus_tcp" if self._delegate_protocol == "modbus_tcp" else None,
            "gateway_protocol": self._delegate_protocol,
            "mapping_mode": self.config.get("mapping_mode"),
        }

    def _topology_summary(self) -> Dict[str, Any]:
        return {
            "profinet_network": self.config.get("profinet_network"),
            "controller_name": self.config.get("controller_name"),
            "station_name": self.config.get("station_name"),
            "device_alias": self.config.get("device_alias"),
            "rack": self.config.get("rack"),
            "slot": self.config.get("slot"),
        }

    def _addressing_summary(self) -> Dict[str, Any]:
        return {
            "access_model": "gateway_northbound",
            "northbound_protocol": self.config.get("gateway_protocol"),
            "host": self.config.get("host"),
            "port": self.config.get("port"),
            "endpoint": self.config.get("endpoint"),
            "unit": self.config.get("unit") if self.config.get("gateway_protocol") == "modbus_tcp" else None,
            "address_base": self.config.get("address_base") if self.config.get("gateway_protocol") == "modbus_tcp" else None,
        }

    def _query_trace(self, query: Dict[str, Any]) -> Dict[str, Any]:
        trace: Dict[str, Any] = {
            "profile": query.get("profile"),
            "gateway_protocol": self.config.get("gateway_protocol"),
            "mapping_mode": self.config.get("mapping_mode"),
        }
        if query.get("node_id") is not None:
            trace["node_id"] = query.get("node_id")
        if isinstance(query.get("node_ids"), list):
            trace["node_count"] = len(query.get("node_ids") or [])
        if query.get("function") is not None:
            trace["function"] = query.get("function")
        if query.get("address") is not None:
            trace["address"] = query.get("address")
        if isinstance(query.get("points"), list):
            trace["point_count"] = len(query.get("points") or [])
        if isinstance(query.get("requests"), list):
            trace["request_count"] = len(query.get("requests") or [])
        return trace

    def _sanitize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        redacted = {}
        for key, value in dict(config or {}).items():
            if key in {"password", "token", "api_key", "client_secret", "private_key_path"} and value:
                redacted[key] = "***"
            else:
                redacted[key] = value
        return redacted

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "y", "on"}:
                return True
            if lowered in {"false", "0", "no", "n", "off", ""}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, *, field: str, minimum: int | None = None, maximum: int | None = None) -> int:
        try:
            out = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and out > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return out

    def _coerce_optional_int(self, value: Any, *, field: str, minimum: int | None = None, maximum: int | None = None) -> int | None:
        if value in (None, ""):
            return None
        return self._coerce_int(value, field=field, minimum=minimum, maximum=maximum)

    def _coerce_float(self, value: Any, *, field: str, minimum: float | None = None) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return out

    def _optional_string(self, value: Any) -> str | None:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

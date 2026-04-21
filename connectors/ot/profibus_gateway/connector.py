from __future__ import annotations

import time
from typing import Any, Dict, List, Tuple

from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, ReadError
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


class ProfibusGatewayConnector(BaseConnector):
    connector_id = "profibus_gateway"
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
                    "protocol": "profibus_gateway",
                    "gateway_protocol": validated["gateway_protocol"],
                    "gateway_family": validated["gateway_family"],
                    "port": validated["port"],
                    "profibus_network": validated.get("profibus_network"),
                },
            )
            log_event(
                "info",
                "profibus_gateway.connect.success",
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
                "profibus_gateway.connect.failed",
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
        source = self._last_source or self.source(source_type="gateway", vendor="generic", extra={"protocol": "profibus_gateway"})
        try:
            delegate = self._require_delegate()
            payload = delegate.test()
            return self._augment_payload(
                payload,
                source=source,
                elapsed_seconds=time.time() - start,
                metadata_extra={
                    "access_path": "gateway_northbound",
                    "profibus_access": "indirect",
                    "gateway_protocol": self._delegate_protocol,
                    "gateway_family": self.config.get("gateway_family"),
                    "native_profibus": False,
                },
            )
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "connection_error"))

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="gateway", vendor="generic", extra={"protocol": "profibus_gateway"})
        try:
            delegate = self._require_delegate()
            effective_query = dict(query or {})
            if "dry_run" not in effective_query and self.config.get("dry_run"):
                effective_query["dry_run"] = True
            profile_name = effective_query.get("profile")
            if profile_name and self.config.get("profiles"):
                profile = self.config["profiles"].get(profile_name)
                if not profile:
                    raise ConfigError(f"Unknown profile: {profile_name}")
            payload = delegate.read(effective_query)
            return self._augment_payload(
                payload,
                source=source,
                elapsed_seconds=time.time() - start,
                metadata_extra={
                    "access_path": "gateway_northbound",
                    "profibus_access": "indirect",
                    "gateway_protocol": self._delegate_protocol,
                    "gateway_family": self.config.get("gateway_family"),
                    "gateway_mapping_mode": self.config.get("mapping_mode"),
                    "native_profibus": False,
                },
            )
        except Exception as exc:
            code = getattr(exc, "code", "read_error")
            details = getattr(exc, "details", {}) if hasattr(exc, "details") else {}
            log_event("error", "profibus_gateway.read.failed", connector=self.connector_id, error=str(exc), query=query, source=source)
            return self.fail(source, str(exc), time.time() - start, code=code, details=details)

    def discover(self) -> List[dict]:
        delegate = self._require_delegate()
        try:
            items = delegate.discover()
            prefix = {
                "connector": self.connector_id,
                "access_path": "gateway_northbound",
                "profibus_access": "indirect",
                "gateway_protocol": self._delegate_protocol,
                "gateway_family": self.config.get("gateway_family"),
                "native_profibus": False,
            }
            out = []
            for item in items:
                if isinstance(item, dict):
                    merged = dict(prefix)
                    merged.update(item)
                    out.append(merged)
                else:
                    out.append({**prefix, "value": item})
            if self.config.get("profiles"):
                out.append(
                    {
                        **prefix,
                        "type": "profiles",
                        "count": len(self.config["profiles"]),
                        "profiles": [self._profile_summary(name, profile) for name, profile in self.config["profiles"].items()],
                    }
                )
            return out
        except Exception as exc:
            raise DiscoverError(str(exc))

    def _validate_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        protocol_raw = str(config.get("gateway_protocol") or config.get("protocol") or "opcua").strip().lower()
        protocol = PROTOCOL_ALIASES.get(protocol_raw)
        if not protocol:
            raise ConfigError("gateway_protocol must be one of: opcua, modbus_tcp")

        host = str(config.get("host") or "").strip()
        endpoint = str(config.get("endpoint") or "").strip()
        if not host and endpoint.startswith("opc.tcp://"):
            host_port = endpoint.split("opc.tcp://", 1)[1].split("/", 1)[0]
            host = host_port.split(":", 1)[0]
        if not host:
            raise ConfigError("host is required")

        default_port = 4840 if protocol == "opcua" else 502
        port = int(config.get("port", default_port))
        if port <= 0 or port > 65535:
            raise ConfigError("port must be between 1 and 65535")

        timeout_seconds = float(config.get("timeout_seconds", self.timeout_seconds))
        if timeout_seconds <= 0 or timeout_seconds > 120:
            raise ConfigError("timeout_seconds must be between 0 and 120")

        max_retries = int(config.get("max_retries", self.max_retries))
        if max_retries < 0 or max_retries > 10:
            raise ConfigError("max_retries must be between 0 and 10")

        profiles = config.get("profiles") or {}
        if profiles and not isinstance(profiles, dict):
            raise ConfigError("profiles must be an object keyed by profile name")

        validated = dict(config)
        validated.update(
            {
                "gateway_protocol": protocol,
                "host": host,
                "port": port,
                "timeout_seconds": timeout_seconds,
                "max_retries": max_retries,
                "vendor": str(config.get("vendor") or "generic"),
                "gateway_family": str(config.get("gateway_family") or "generic_profibus_gateway"),
                "mapping_mode": str(config.get("mapping_mode") or ("opcua_nodes" if protocol == "opcua" else "modbus_registers")),
                "dry_run": bool(config.get("dry_run", False)),
                "profiles": profiles,
                "profibus_network": config.get("profibus_network"),
                "device_alias": config.get("device_alias"),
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
        base["source_type"] = "gateway"
        if self._looks_opcua(validated):
            if not base.get("endpoint"):
                path = str(base.get("path") or "")
                if path and not path.startswith("/"):
                    path = "/" + path
                base["endpoint"] = f"opc.tcp://{validated['host']}:{validated['port']}{path}"
            return base
        base.setdefault("unit", int(validated.get("unit", 1)))
        base.setdefault("address_base", validated.get("address_base", "zero"))
        return base

    def _looks_opcua(self, validated: Dict[str, Any]) -> bool:
        return validated["gateway_protocol"] == "opcua"

    def _require_delegate(self) -> BaseConnector:
        if not self.connected or not self._delegate:
            raise ConfigError("Connector is not connected")
        return self._delegate

    def _augment_payload(self, payload: dict, *, source: Dict[str, Any], elapsed_seconds: float, metadata_extra: Dict[str, Any]) -> dict:
        out = dict(payload or {})
        out["connector"] = self.connector_id
        out["source"] = dict(source)
        out["elapsed_seconds"] = round(float(elapsed_seconds), 3)
        data = dict(out.get("data") or {})
        metadata = dict(data.get("metadata") or {})
        metadata.update(metadata_extra)
        data["metadata"] = metadata
        data["domain"] = self._normalize_domain(data.get("domain"))
        out["data"] = data
        return out

    def _normalize_domain(self, domain: Any) -> str:
        value = str(domain or "raw").strip().lower()
        if value in {"production", "maintenance", "energy", "quality", "raw"}:
            return value
        aliases = {
            "telemetry": "raw",
            "gateway": "raw",
            "operations": "production",
        }
        return aliases.get(value, "raw")

    def _profile_summary(self, name: str, profile: Dict[str, Any]) -> Dict[str, Any]:
        query_keys = sorted([key for key in profile.keys() if key not in {"password", "token", "api_key"}])
        return {"name": name, "query_keys": query_keys}

    def _sanitize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        redacted = {}
        for key, value in dict(config or {}).items():
            if key in {"password", "token", "api_key", "client_secret", "private_key_path"} and value:
                redacted[key] = "***"
            else:
                redacted[key] = value
        return redacted

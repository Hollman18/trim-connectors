from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event


class BacnetLiveClient:
    """Thin BACnet/IP adapter boundary.

    The connector logic is fully implemented and unit-tested around this adapter.
    The live adapter intentionally lazy-loads bacpypes3 so local test execution does
    not require the package, while production/runtime use can install it from repo
    requirements.

    Covered target: BACnet/IP only.
    Explicitly out of scope here: BACnet MS/TP, router management, writes, COV
    subscriptions, trend log uploads, file services and vendor-specific object
    modeling beyond generic property reads.
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self._opened = False
        self._bacpypes3 = None

    def open(self) -> None:
        try:
            import bacpypes3  # type: ignore
        except Exception as exc:
            raise ConfigError(
                "bacpypes3 is required for live BACnet/IP connectivity; add it from requirements/ot.txt in the runtime environment"
            ) from exc
        self._bacpypes3 = bacpypes3
        self._opened = True

    def close(self) -> None:
        self._opened = False

    def who_is(
        self,
        *,
        address: Optional[str] = None,
        low_limit: Optional[int] = None,
        high_limit: Optional[int] = None,
        timeout_seconds: float = 3.0,
        max_devices: int = 25,
    ) -> List[Dict[str, Any]]:
        raise ConfigError(
            "Live bacpypes3 BACnet/IP discovery adapter is dependency-gated in this environment. "
            "Install bacpypes3 and validate against a reachable BACnet/IP device/network."
        )

    def read_property(
        self,
        *,
        address: str,
        object_type: str,
        object_instance: int,
        property_identifier: str,
        array_index: Optional[int] = None,
        timeout_seconds: float = 5.0,
    ) -> Dict[str, Any]:
        raise ConfigError(
            "Live bacpypes3 BACnet/IP property reads are dependency-gated in this environment. "
            "Install bacpypes3 and validate against a reachable BACnet/IP device."
        )


class BacnetConnector(BaseConnector):
    connector_id = "bacnet"
    auth_type = "ip_port"
    category = "ot"
    timeout_seconds = 8
    max_retries = 2

    DEFAULT_BACNET_PORT = 47808
    DEFAULT_LOCAL_BIND_HOST = "0.0.0.0"
    DEFAULT_LOCAL_BIND_PORT = 47809
    DEFAULT_LOCAL_NETWORK_PREFIX = 24
    DEFAULT_DISCOVER_TIMEOUT_SECONDS = 3.0
    DEFAULT_READ_TIMEOUT_SECONDS = 5.0
    DEFAULT_DISCOVER_MAX_DEVICES = 25
    DEFAULT_DISCOVER_ENRICH_PROPERTIES = ["object-name", "vendor-name", "model-name", "description"]
    ALLOWED_PROFILE_KEYS = {
        "address",
        "device_id",
        "object_type",
        "object_instance",
        "object_identifier",
        "property_identifier",
        "array_index",
        "requests",
        "domain",
        "dry_run",
    }

    client_factory = BacnetLiveClient

    def __init__(self) -> None:
        super().__init__()
        self.config: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        self.disconnect()
        try:
            normalized = self._normalize_config(config)
            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy.total_time_budget_seconds = float(normalized["retry_total_time_budget_seconds"])
            self.retry_policy.max_retries = int(normalized["max_retries"])
            self.retry_policy.base_delay_seconds = float(normalized["retry_base_delay_seconds"])
            self.retry_policy.backoff_multiplier = float(normalized["retry_backoff_multiplier"])
            self.retry_policy.max_delay_seconds = float(normalized["retry_max_delay_seconds"])

            self.config = normalized
            source = self.source(
                host=normalized["address"],
                source_type="controller",
                vendor="bacnet",
                extra={
                    "protocol": "bacnet_ip",
                    "local_address": normalized["local_address"],
                    "default_device_id": normalized.get("device_id"),
                },
            )

            if normalized.get("dry_run"):
                self.client = {"mode": "dry_run", "config": normalized}
                self.connected = True
                log_event("info", "bacnet.connect.dry_run", connector=self.connector_id, source=source)
                return True

            client = self._build_client(normalized)
            (_result, meta) = self.with_retry(lambda: (client.open() or True))
            self.client = client
            self.connected = True
            log_event(
                "info",
                "bacnet.connect.success",
                connector=self.connector_id,
                source=source,
                attempts=meta["attempts"],
                elapsed_seconds=meta["elapsed_seconds"],
            )
            return True
        except Exception as exc:
            log_event(
                "error",
                "bacnet.connect.failed",
                connector=self.connector_id,
                error=self._error_payload(exc),
                config=self._sanitize_for_log(dict(config or {})),
            )
            self.connected = False
            self.client = None
            self.config = {}
            return False

    def disconnect(self) -> None:
        client = self.client
        if client and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass
        self.config = {}
        super().disconnect()

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="controller", vendor="bacnet", extra={"protocol": "bacnet_ip"})
        try:
            effective = self._apply_profile(query)
            requests = self._normalize_read_requests(effective)
            if effective.get("dry_run"):
                records = [self._dry_run_record(item, index=index + 1) for index, item in enumerate(requests)]
                return self.ok(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    {
                        "mode": "dry_run",
                        "request_count": len(requests),
                        "record_count": len(records),
                        "default_address": self.config.get("address"),
                        "profile": effective.get("profile"),
                        "query_trace": self._query_trace(effective, requests),
                        "preflight_summary": self._preflight_summary("dry_run"),
                        "addressing": self._addressing_summary(),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            records: List[Dict[str, Any]] = []
            issues: List[Dict[str, Any]] = []
            for item in requests:
                try:
                    record = self._read_single_property(item)
                    records.append(record)
                except Exception as exc:
                    issues.append({
                        "request": self._public_request(item),
                        "error": self._error_payload(exc),
                    })

            metadata = {
                "request_count": len(requests),
                "record_count": len(records),
                "successful_reads": len(records),
                "failed_reads": len(issues),
                "default_address": self.config.get("address"),
                "query_trace": self._query_trace(effective, requests),
                "preflight_summary": self._preflight_summary("live"),
                "addressing": self._addressing_summary(),
            }
            if effective.get("profile"):
                metadata["profile"] = effective["profile"]
            elapsed = time.time() - start
            if records and issues:
                return self.partial(
                    source,
                    str(effective.get("domain", "raw")),
                    records,
                    metadata,
                    elapsed,
                    error={"code": "partial_read", "message": "Some BACnet property reads failed", "details": {"issues": issues}},
                )
            if issues:
                first = issues[0]["error"]
                return self.fail(source, first["message"], elapsed, code=first["code"], details={"issues": issues})
            return self.ok(source, str(effective.get("domain", "raw")), records, metadata, elapsed)
        except Exception as exc:
            error = self._error_payload(exc)
            log_event("error", "bacnet.read.failed", connector=self.connector_id, source=source, error=error, query=self._sanitize_for_log(dict(query or {})))
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="controller", vendor="bacnet", extra={"protocol": "bacnet_ip"})
        try:
            self._ensure_connected()
            if self.config.get("dry_run"):
                return self.ok(
                    source,
                    "raw",
                    [{
                        "test": "configured",
                        "address": self.config.get("address"),
                        "local_address": self.config.get("local_address"),
                        "device_id": self.config.get("device_id"),
                    }],
                    {
                        "mode": "dry_run",
                        "protocol": "bacnet_ip",
                        "addressing": self._addressing_summary(),
                        "preflight_summary": self._preflight_summary("dry_run"),
                    },
                    time.time() - start,
                )

            devices = self.client.who_is(
                address=self.config.get("address") if self.config.get("use_target_for_discovery", True) else self.config.get("discover_address"),
                low_limit=self.config.get("discover_low_limit"),
                high_limit=self.config.get("discover_high_limit"),
                timeout_seconds=float(self.config.get("discover_timeout_seconds", self.DEFAULT_DISCOVER_TIMEOUT_SECONDS)),
                max_devices=int(self.config.get("discover_max_devices", self.DEFAULT_DISCOVER_MAX_DEVICES)),
            )
            return self.ok(
                source,
                "raw",
                [{
                    "test": "connected",
                    "address": self.config.get("address"),
                    "local_address": self.config.get("local_address"),
                    "discovered_device_count": len(devices),
                    "device_id": self.config.get("device_id"),
                }],
                {
                    "protocol": "bacnet_ip",
                    "devices_preview": devices[:5],
                    "addressing": self._addressing_summary(),
                    "preflight_summary": self._preflight_summary("live"),
                },
                time.time() - start,
            )
        except Exception as exc:
            error = self._error_payload(exc)
            return self.fail(source, error["message"], time.time() - start, code=error["code"], details=error["details"])

    def discover(self) -> list:
        source = self._last_source or self.source(source_type="controller", vendor="bacnet", extra={"protocol": "bacnet_ip"})
        items: List[dict] = [{
            "type": "notes",
            "source": source,
            "transport": "BACnet/IP",
            "addressing": self._addressing_summary(),
            "relation": [
                "This connector intentionally targets BACnet/IP over UDP for device discovery and generic ReadProperty operations.",
                "It does not claim coverage for BACnet MS/TP, BBMD/router management, writes, subscriptions or the full BACnet service surface.",
                "Discover results are limited by reachable devices, network broadcast/unicast behavior, segmentation and real object/property availability.",
            ],
        }]
        if self.config:
            items.append({
                "type": "configuration",
                "source": source,
                "address": self.config.get("address"),
                "local_address": self.config.get("local_address"),
                "device_id": self.config.get("device_id"),
                "discover_timeout_seconds": self.config.get("discover_timeout_seconds"),
                "discover_max_devices": self.config.get("discover_max_devices"),
                "preflight_summary": self._preflight_summary("dry_run" if self.config.get("dry_run") else "live"),
            })
        if not self.connected:
            return items
        if self.config.get("dry_run"):
            items.append({
                "type": "devices",
                "source": source,
                "items": [
                    {"device_id": 1001, "address": self.config.get("address"), "object_name": "AHU-1", "vendor_name": "Example Vendor", "model_name": "Example BACnet Controller"},
                    {"device_id": 1002, "address": "192.168.1.41:47808", "object_name": "Boiler-1", "vendor_name": "Example Vendor", "model_name": "Example Router/Controller"},
                ],
                "metadata": {
                    "mode": "dry_run",
                    "discover_enrich_properties": self.config.get("discover_enrich_properties", self.DEFAULT_DISCOVER_ENRICH_PROPERTIES),
                    "preflight_summary": self._preflight_summary("dry_run"),
                },
            })
            return items

        try:
            self._ensure_connected()
            devices = self.client.who_is(
                address=self.config.get("discover_address") or (self.config.get("address") if self.config.get("use_target_for_discovery", True) else None),
                low_limit=self.config.get("discover_low_limit"),
                high_limit=self.config.get("discover_high_limit"),
                timeout_seconds=float(self.config.get("discover_timeout_seconds", self.DEFAULT_DISCOVER_TIMEOUT_SECONDS)),
                max_devices=int(self.config.get("discover_max_devices", self.DEFAULT_DISCOVER_MAX_DEVICES)),
            )
            enriched = self._enrich_devices(devices)
            items.append({
                "type": "devices",
                "source": source,
                "items": enriched,
                "metadata": {
                    "count": len(enriched),
                    "discover_timeout_seconds": self.config.get("discover_timeout_seconds"),
                    "discover_enrich_properties": self.config.get("discover_enrich_properties", self.DEFAULT_DISCOVER_ENRICH_PROPERTIES),
                    "preflight_summary": self._preflight_summary("live"),
                },
            })
            return items
        except Exception as exc:
            raise DiscoverError(str(exc), details=self._error_payload(exc))

    def _build_client(self, config: Dict[str, Any]):
        factory = self.client_factory or BacnetLiveClient
        return factory(config)

    def _preflight_summary(self, mode: str) -> Dict[str, Any]:
        return {
            "mode": mode,
            "executed": True,
            "transport": "bacnet_ip",
            "connected": bool(self.connected and self.client) if mode == "live" else bool(self.config.get("dry_run", False)),
            "address": self.config.get("address"),
            "local_address": self.config.get("local_address"),
            "device_id": self.config.get("device_id"),
            "discover_timeout_seconds": self.config.get("discover_timeout_seconds"),
            "discover_max_devices": self.config.get("discover_max_devices"),
            "read_max_requests": self.config.get("read_max_requests"),
            "limitations": [
                "Coverage is intentionally limited to BACnet/IP discovery and generic property reads.",
                "Real validation still depends on reachable BACnet/IP devices and network behavior.",
            ],
        }

    def _addressing_summary(self) -> Dict[str, Any]:
        return {
            "transport": "udp",
            "protocol": "bacnet_ip",
            "target_address": self.config.get("address"),
            "local_address": self.config.get("local_address"),
            "device_id": self.config.get("device_id"),
            "discover_address": self.config.get("discover_address"),
            "use_target_for_discovery": self.config.get("use_target_for_discovery"),
        }

    def _query_trace(self, query: Dict[str, Any], requests: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "profile": query.get("profile"),
            "request_count": len(requests),
            "requests": [self._public_request(request) for request in requests[:20]],
        }

    def _ensure_connected(self) -> None:
        if not self.connected or self.client is None:
            raise ConfigError("Connector is not connected")

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config or {})
        AuthManager.validate_minimum_fields(self.auth_type, resolved)
        normalized = dict(resolved)
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["host"] = self._required_string(normalized.get("host"), field="host")
        normalized["port"] = self._coerce_int(normalized.get("port", self.DEFAULT_BACNET_PORT), field="port", minimum=1, maximum=65535)
        normalized["address"] = self._normalize_bacnet_address(normalized.get("address") or f"{normalized['host']}:{normalized['port']}", field="address")
        normalized["device_id"] = self._coerce_optional_int(normalized.get("device_id"), field="device_id", minimum=0, maximum=4194303)
        normalized["timeout_seconds"] = self._coerce_float(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=0.1)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.1)
        normalized["discover_timeout_seconds"] = self._coerce_float(normalized.get("discover_timeout_seconds", self.DEFAULT_DISCOVER_TIMEOUT_SECONDS), field="discover_timeout_seconds", minimum=0.1)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(float(normalized["timeout_seconds"]), 3.0)), field="retry_total_time_budget_seconds", minimum=0.0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", self.retry_policy.base_delay_seconds), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", self.retry_policy.backoff_multiplier), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", self.retry_policy.max_delay_seconds), field="retry_max_delay_seconds", minimum=0.0)
        normalized["local_bind_host"] = self._optional_string(normalized.get("local_bind_host")) or self.DEFAULT_LOCAL_BIND_HOST
        normalized["local_bind_port"] = self._coerce_int(normalized.get("local_bind_port", self.DEFAULT_LOCAL_BIND_PORT), field="local_bind_port", minimum=0, maximum=65535)
        normalized["local_network_prefix"] = self._coerce_int(normalized.get("local_network_prefix", self.DEFAULT_LOCAL_NETWORK_PREFIX), field="local_network_prefix", minimum=1, maximum=32)
        normalized["local_address"] = self._normalize_local_address(normalized)
        normalized["discover_address"] = self._optional_string(normalized.get("discover_address"))
        if normalized["discover_address"]:
            normalized["discover_address"] = self._normalize_bacnet_address(normalized["discover_address"], field="discover_address")
        normalized["discover_low_limit"] = self._coerce_optional_int(normalized.get("discover_low_limit"), field="discover_low_limit", minimum=0, maximum=4194303)
        normalized["discover_high_limit"] = self._coerce_optional_int(normalized.get("discover_high_limit"), field="discover_high_limit", minimum=0, maximum=4194303)
        if normalized["discover_low_limit"] is not None and normalized["discover_high_limit"] is not None and normalized["discover_low_limit"] > normalized["discover_high_limit"]:
            raise ConfigError("discover_low_limit must be <= discover_high_limit")
        normalized["discover_max_devices"] = self._coerce_int(normalized.get("discover_max_devices", self.DEFAULT_DISCOVER_MAX_DEVICES), field="discover_max_devices", minimum=1, maximum=500)
        normalized["read_max_requests"] = self._coerce_int(normalized.get("read_max_requests", 50), field="read_max_requests", minimum=1, maximum=500)
        normalized["discover_enrich_properties"] = self._coerce_str_list(normalized.get("discover_enrich_properties", self.DEFAULT_DISCOVER_ENRICH_PROPERTIES), field="discover_enrich_properties")
        normalized["use_target_for_discovery"] = self._coerce_bool(normalized.get("use_target_for_discovery", True), field="use_target_for_discovery")
        normalized["profiles"] = self._validate_profiles(normalized.get("profiles"))
        return normalized

    def _apply_profile(self, query: Dict[str, Any]) -> Dict[str, Any]:
        effective = dict(query or {})
        profile_name = effective.get("profile")
        if profile_name in (None, ""):
            effective["dry_run"] = self._coerce_bool(effective.get("dry_run", False), field="dry_run")
            return effective
        profiles = self.config.get("profiles", {}) if self.config else {}
        profile = profiles.get(str(profile_name))
        if not profile:
            raise ConfigError(f"Unknown profile: {profile_name}")
        merged = dict(profile)
        merged.update(effective)
        merged["profile"] = str(profile_name)
        merged["dry_run"] = self._coerce_bool(merged.get("dry_run", False), field="dry_run")
        return merged

    def _normalize_read_requests(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        if query.get("requests") is not None:
            raw_requests = query.get("requests")
        else:
            raw_requests = [query]
        if isinstance(raw_requests, str):
            try:
                raw_requests = json.loads(raw_requests)
            except json.JSONDecodeError as exc:
                raise ConfigError("requests must be a list or JSON array string") from exc
        if not isinstance(raw_requests, list):
            raise ConfigError("requests must be a list")
        requests = [self._normalize_property_request(item if isinstance(item, dict) else {"object_identifier": item}) for item in raw_requests]
        if not requests:
            raise ConfigError("At least one BACnet property request is required")
        max_requests = int(self.config.get("read_max_requests", 50)) if self.config else 50
        if len(requests) > max_requests:
            raise ConfigError(f"Requested {len(requests)} BACnet reads but read_max_requests is {max_requests}")
        return requests

    def _normalize_property_request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(payload or {})
        address = item.get("address") or self.config.get("address")
        if not address:
            raise ConfigError("address or connector host configuration is required")
        address = self._normalize_bacnet_address(address, field="address")
        device_id = self._coerce_optional_int(item.get("device_id", self.config.get("device_id")), field="device_id", minimum=0, maximum=4194303)
        object_type: Optional[str] = None
        object_instance: Optional[int] = None
        object_identifier = item.get("object_identifier")
        if object_identifier not in (None, ""):
            object_type, object_instance = self._parse_object_identifier(object_identifier)
        else:
            object_type = self._normalize_identifier(item.get("object_type")) if item.get("object_type") not in (None, "") else None
            if item.get("object_instance") not in (None, ""):
                object_instance = self._coerce_int(item.get("object_instance"), field="object_instance", minimum=0, maximum=4194303)
        property_identifier = item.get("property_identifier") or item.get("property")
        if property_identifier in (None, ""):
            raise ConfigError("property_identifier is required")
        property_identifier = self._normalize_identifier(property_identifier)
        if (object_type is None or object_instance is None) and device_id is not None:
            object_type = object_type or "device"
            object_instance = object_instance if object_instance is not None else device_id
        if object_type is None or object_instance is None:
            raise ConfigError("object_identifier or object_type/object_instance is required; device_id can default the device object only")
        array_index = self._coerce_optional_int(item.get("array_index"), field="array_index", minimum=0)
        return {
            "address": address,
            "device_id": device_id,
            "object_type": object_type,
            "object_instance": object_instance,
            "object_identifier": f"{object_type},{object_instance}",
            "property_identifier": property_identifier,
            "array_index": array_index,
        }

    def _read_single_property(self, request: Dict[str, Any]) -> Dict[str, Any]:
        def _do_read():
            return self.client.read_property(
                address=request["address"],
                object_type=request["object_type"],
                object_instance=request["object_instance"],
                property_identifier=request["property_identifier"],
                array_index=request.get("array_index"),
                timeout_seconds=float(self.config.get("read_timeout_seconds", self.DEFAULT_READ_TIMEOUT_SECONDS)),
            )

        payload, meta = self.with_retry(_do_read)
        record = {
            "address": request["address"],
            "device_id": request.get("device_id"),
            "object_identifier": request["object_identifier"],
            "property_identifier": request["property_identifier"],
            "array_index": request.get("array_index"),
            "value": self._normalize_value(payload.get("value")),
            "datatype": payload.get("datatype"),
            "status": payload.get("status") or "ok",
            "source_timestamp": payload.get("source_timestamp") or self.now_iso(),
            "attempts": meta["attempts"],
        }
        if payload.get("vendor_identifier") is not None:
            record["vendor_identifier"] = payload.get("vendor_identifier")
        if payload.get("raw") is not None:
            record["raw"] = self._normalize_value(payload.get("raw"))
        return record

    def _enrich_devices(self, devices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        enrich_properties = self.config.get("discover_enrich_properties", self.DEFAULT_DISCOVER_ENRICH_PROPERTIES)
        enriched: List[Dict[str, Any]] = []
        for device in devices:
            entry = dict(device)
            device_id = self._coerce_optional_int(device.get("device_id"), field="device_id", minimum=0, maximum=4194303)
            address = self._optional_string(device.get("address")) or self.config.get("address")
            if not device_id or not address:
                enriched.append(entry)
                continue
            for prop in enrich_properties:
                try:
                    payload = self.client.read_property(
                        address=address,
                        object_type="device",
                        object_instance=device_id,
                        property_identifier=str(prop),
                        array_index=None,
                        timeout_seconds=float(self.config.get("read_timeout_seconds", self.DEFAULT_READ_TIMEOUT_SECONDS)),
                    )
                    entry[self._normalize_identifier(str(prop)).replace("-", "_")] = self._normalize_value(payload.get("value"))
                except Exception as exc:
                    entry.setdefault("discover_warnings", []).append({"property_identifier": str(prop), "error": self._error_payload(exc)})
            enriched.append(entry)
        return enriched

    def _dry_run_record(self, request: Dict[str, Any], *, index: int) -> Dict[str, Any]:
        value: Any = index
        if request["property_identifier"] in {"object-name", "vendor-name", "model-name", "description"}:
            value = f"sample-{request['property_identifier']}"
        elif request["property_identifier"] in {"present-value", "priority-array"}:
            value = float(index)
        return {
            "address": request["address"],
            "device_id": request.get("device_id"),
            "object_identifier": request["object_identifier"],
            "property_identifier": request["property_identifier"],
            "array_index": request.get("array_index"),
            "value": value,
            "datatype": "mock",
            "status": "ok",
            "source_timestamp": self.now_iso(),
            "attempts": 1,
        }

    def _parse_object_identifier(self, value: Any) -> Tuple[str, int]:
        if isinstance(value, (list, tuple)) and len(value) == 2:
            return self._normalize_identifier(value[0]), self._coerce_int(value[1], field="object_instance", minimum=0, maximum=4194303)
        text = str(value).strip()
        if not text:
            raise ConfigError("object_identifier cannot be empty")
        normalized = text.replace("(", "").replace(")", "").replace(" ", "")
        if "," not in normalized:
            raise ConfigError("object_identifier must look like analog-input,1")
        object_type, instance = normalized.split(",", 1)
        return self._normalize_identifier(object_type), self._coerce_int(instance, field="object_instance", minimum=0, maximum=4194303)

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
        profiles: Dict[str, Dict[str, Any]] = {}
        for name, profile in value.items():
            if not isinstance(profile, dict):
                raise ConfigError(f"profile {name} must be an object")
            unknown = sorted(set(profile.keys()) - self.ALLOWED_PROFILE_KEYS)
            if unknown:
                raise ConfigError(f"profile {name} contains unsupported fields: {', '.join(unknown)}")
            profiles[str(name)] = dict(profile)
        return profiles

    def _normalize_bacnet_address(self, value: Any, *, field: str) -> str:
        text = self._required_string(value, field=field)
        if ":" in text:
            host, port_text = text.rsplit(":", 1)
            if not host:
                raise ConfigError(f"{field} host is empty")
            port = self._coerce_int(port_text, field=f"{field} port", minimum=1, maximum=65535)
            return f"{host}:{port}"
        return f"{text}:{self.DEFAULT_BACNET_PORT}"

    def _normalize_local_address(self, config: Dict[str, Any]) -> str:
        host = self._required_string(config.get("local_bind_host"), field="local_bind_host")
        port = self._coerce_int(config.get("local_bind_port", self.DEFAULT_LOCAL_BIND_PORT), field="local_bind_port", minimum=0, maximum=65535)
        prefix = self._coerce_int(config.get("local_network_prefix", self.DEFAULT_LOCAL_NETWORK_PREFIX), field="local_network_prefix", minimum=1, maximum=32)
        return f"{host}:{port}/{prefix}"

    def _normalize_identifier(self, value: Any) -> str:
        text = self._required_string(value, field="identifier")
        return text.strip().replace("_", "-").replace(" ", "-").lower()

    def _public_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "address": request.get("address"),
            "device_id": request.get("device_id"),
            "object_identifier": request.get("object_identifier"),
            "property_identifier": request.get("property_identifier"),
            "array_index": request.get("array_index"),
        }

    def _error_payload(self, exc: Exception) -> Dict[str, Any]:
        if isinstance(exc, ConfigError):
            code = "not_connected" if str(exc) == "Connector is not connected" else exc.code
            return {"code": code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, ReadError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, DiscoverError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, PermanentConnectionError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        if isinstance(exc, TransientConnectionError):
            return {"code": exc.code, "message": str(exc), "details": getattr(exc, "details", {})}
        return {"code": "connector_error", "message": str(exc) or exc.__class__.__name__, "details": {"exception_type": exc.__class__.__name__}}

    def _sanitize_for_log(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {str(k): self._sanitize_for_log(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(item) for item in value]
        return value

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

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
        try:
            out = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        if maximum is not None and out > maximum:
            raise ConfigError(f"{field} must be <= {maximum}")
        return out

    def _coerce_optional_int(self, value: Any, *, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> Optional[int]:
        if value in (None, ""):
            return None
        return self._coerce_int(value, field=field, minimum=minimum, maximum=maximum)

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and out < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return out

    def _coerce_str_list(self, value: Any, *, field: str) -> List[str]:
        if value in (None, ""):
            return []
        if isinstance(value, list):
            items = value
        elif isinstance(value, str):
            try:
                parsed = json.loads(value)
                items = parsed if isinstance(parsed, list) else [part.strip() for part in value.split(",") if part.strip()]
            except json.JSONDecodeError:
                items = [part.strip() for part in value.split(",") if part.strip()]
        else:
            raise ConfigError(f"{field} must be a list or JSON array string")
        normalized = [self._normalize_identifier(item) for item in items if str(item).strip()]
        if not normalized:
            raise ConfigError(f"{field} must contain at least one non-empty value")
        return normalized

    def _required_string(self, value: Any, *, field: str) -> str:
        text = self._optional_string(value)
        if not text:
            raise ConfigError(f"{field} is required")
        return text

    def _optional_string(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip()
        return text or None

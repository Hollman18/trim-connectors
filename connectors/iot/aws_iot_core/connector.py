from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import AuthError, ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import RetryPolicy


class AwsIotCoreConnector(BaseConnector):
    connector_id = "aws_iot_core"
    auth_type = "credentials"
    category = "iot"

    DEFAULT_REGION = "us-east-1"
    DEFAULT_ENDPOINT_TYPE = "iot:Data-ATS"
    DEFAULT_CONNECT_CHECK = "describe_endpoint"
    VALID_CONNECT_CHECKS = {"none", "describe_endpoint", "list_things"}
    VALID_READ_OPERATIONS = {"thing_shadow", "shadow", "named_shadow", "thing", "thing_group"}

    def __init__(self) -> None:
        super().__init__()
        self.client = None
        self._iot_client = None
        self._iot_data_client = None
        self._session = None
        self._config: Dict[str, Any] = {}
        self._resolved_endpoint: Optional[str] = None
        self._last_connect_mode = "live"
        self._last_connect_details: Dict[str, Any] = {}

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        normalized = dict(resolved)

        if normalized.get("access_key") and not normalized.get("aws_access_key_id"):
            normalized["aws_access_key_id"] = normalized["access_key"]
        if normalized.get("secret_key") and not normalized.get("aws_secret_access_key"):
            normalized["aws_secret_access_key"] = normalized["secret_key"]
        if normalized.get("token") and not normalized.get("aws_session_token"):
            normalized["aws_session_token"] = normalized["token"]
        if normalized.get("endpoint") and not normalized.get("host"):
            normalized["host"] = normalized["endpoint"]
        if normalized.get("thing") and not normalized.get("thing_name"):
            normalized["thing_name"] = normalized["thing"]

        normalized["region"] = str(normalized.get("region") or normalized.get("aws_region") or self.DEFAULT_REGION).strip()
        normalized["endpoint_type"] = str(normalized.get("endpoint_type") or self.DEFAULT_ENDPOINT_TYPE).strip()
        normalized["host"] = str(normalized.get("host") or "").strip()
        normalized["thing_name"] = str(normalized.get("thing_name") or "").strip()
        normalized["shadow_name"] = str(normalized.get("shadow_name") or "").strip()
        normalized["profile"] = str(normalized.get("profile") or "").strip()
        normalized["connect_check"] = str(normalized.get("connect_check") or self.DEFAULT_CONNECT_CHECK).strip().lower()
        normalized["dry_run"] = bool(normalized.get("dry_run", False))
        normalized["timeout_seconds"] = int(normalized.get("timeout_seconds", self.timeout_seconds))
        normalized["connect_timeout_seconds"] = float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]))
        normalized["read_timeout_seconds"] = float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]))
        normalized["max_retries"] = int(normalized.get("max_retries", self.max_retries))
        normalized["discover_max_results"] = int(normalized.get("discover_max_results", 25))
        normalized["include_groups_in_discover"] = bool(normalized.get("include_groups_in_discover", True))
        normalized["include_named_shadows_in_discover"] = bool(normalized.get("include_named_shadows_in_discover", True))

        if not normalized["region"]:
            raise ConfigError("region is required")
        if normalized["connect_check"] not in self.VALID_CONNECT_CHECKS:
            raise ConfigError(f"connect_check must be one of {', '.join(sorted(self.VALID_CONNECT_CHECKS))}")
        if normalized["timeout_seconds"] <= 0:
            raise ConfigError("timeout_seconds must be > 0")
        if normalized["connect_timeout_seconds"] <= 0:
            raise ConfigError("connect_timeout_seconds must be > 0")
        if normalized["read_timeout_seconds"] <= 0:
            raise ConfigError("read_timeout_seconds must be > 0")
        if normalized["max_retries"] < 0:
            raise ConfigError("max_retries must be >= 0")
        if normalized["discover_max_results"] <= 0 or normalized["discover_max_results"] > 250:
            raise ConfigError("discover_max_results must be between 1 and 250")
        if normalized.get("profile") and (normalized.get("aws_access_key_id") or normalized.get("aws_secret_access_key")):
            raise ConfigError("Use profile or static keys, not both at the same time")
        if normalized.get("aws_access_key_id") and not normalized.get("aws_secret_access_key"):
            raise ConfigError("aws_secret_access_key is required when aws_access_key_id is provided")
        if normalized.get("aws_session_token") and not normalized.get("aws_access_key_id"):
            raise ConfigError("aws_session_token requires aws_access_key_id and aws_secret_access_key")

        return normalized

    def _build_session_kwargs(self, config: dict) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {"region_name": config["region"]}
        if config.get("profile"):
            kwargs["profile_name"] = config["profile"]
        if config.get("aws_access_key_id"):
            kwargs["aws_access_key_id"] = config["aws_access_key_id"]
            kwargs["aws_secret_access_key"] = config.get("aws_secret_access_key")
        if config.get("aws_session_token"):
            kwargs["aws_session_token"] = config["aws_session_token"]
        return kwargs

    def _load_aws_sdk(self):
        try:
            import boto3  # type: ignore
            from botocore.config import Config as BotocoreConfig  # type: ignore
            from botocore.exceptions import (  # type: ignore
                BotoCoreError,
                ClientError,
                EndpointConnectionError,
                NoCredentialsError,
                ParamValidationError,
                ProfileNotFound,
            )
        except Exception as exc:  # pragma: no cover - exercised indirectly
            raise PermanentConnectionError(
                "AWS SDK is not available. Install boto3/botocore before using aws_iot_core",
                details={"error": str(exc)},
            ) from exc
        return {
            "boto3": boto3,
            "Config": BotocoreConfig,
            "ClientError": ClientError,
            "BotoCoreError": BotoCoreError,
            "EndpointConnectionError": EndpointConnectionError,
            "NoCredentialsError": NoCredentialsError,
            "ProfileNotFound": ProfileNotFound,
            "ParamValidationError": ParamValidationError,
        }

    def _build_botocore_config(self, sdk: dict, config: dict):
        return sdk["Config"](
            connect_timeout=float(config["connect_timeout_seconds"]),
            read_timeout=float(config["read_timeout_seconds"]),
            retries={"max_attempts": int(config["max_retries"]) + 1, "mode": "adaptive"},
            user_agent_extra="trim-connectors/aws_iot_core",
        )

    def _sdk_client_error_code(self, exc: Exception) -> str:
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            payload = response.get("Error") or {}
            code = payload.get("Code") or payload.get("code")
            if code:
                return str(code)
        return exc.__class__.__name__

    def _classify_exception(self, exc: Exception) -> tuple[str, str, dict]:
        details = getattr(exc, "details", {}) or {}
        if isinstance(exc, ConfigError):
            return exc.code, str(exc), details
        if isinstance(exc, AuthError):
            return exc.code, str(exc), details
        if isinstance(exc, (PermanentConnectionError, TransientConnectionError, ReadError, DiscoverError)):
            return exc.code, str(exc), details

        sdk = None
        try:
            sdk = self._load_aws_sdk()
        except Exception:
            sdk = None

        if sdk is not None:
            if isinstance(exc, sdk["NoCredentialsError"]):
                return "auth_error", "AWS credentials were not found", details
            if isinstance(exc, sdk["ProfileNotFound"]):
                return "auth_error", str(exc), details
            if isinstance(exc, sdk["ParamValidationError"]):
                return "config_error", str(exc), details
            if isinstance(exc, sdk["EndpointConnectionError"]):
                return "transient_connection_error", str(exc), details
            if isinstance(exc, sdk["ClientError"]):
                aws_code = self._sdk_client_error_code(exc)
                aws_message = (
                    (getattr(exc, "response", {}) or {}).get("Error", {}).get("Message")
                    or str(exc)
                )
                merged_details = {**details, "aws_code": aws_code}
                auth_codes = {
                    "AccessDeniedException",
                    "UnauthorizedException",
                    "UnrecognizedClientException",
                    "InvalidSignatureException",
                    "ExpiredTokenException",
                    "ForbiddenException",
                }
                transient_codes = {"ThrottlingException", "TooManyRequestsException", "ServiceUnavailableException", "InternalFailureException"}
                not_found_codes = {"ResourceNotFoundException"}
                if aws_code in auth_codes:
                    return "auth_error", aws_message, merged_details
                if aws_code in transient_codes:
                    return "transient_connection_error", aws_message, merged_details
                if aws_code in not_found_codes:
                    return "read_error", aws_message, merged_details
                return "aws_client_error", aws_message, merged_details
            if isinstance(exc, sdk["BotoCoreError"]):
                return "transient_connection_error", str(exc), details

        return getattr(exc, "code", "exception"), str(exc), details

    def _shadow_payload_to_record(self, payload: dict, thing_name: str, shadow_name: str = "") -> dict:
        return {
            "thing_name": thing_name,
            "shadow_name": shadow_name or None,
            "state": payload.get("state", {}),
            "metadata": payload.get("metadata", {}),
            "version": payload.get("version"),
            "timestamp": payload.get("timestamp"),
            "client_token": payload.get("clientToken"),
            "raw": payload,
        }

    def _thing_payload_to_record(self, payload: dict) -> dict:
        attributes = payload.get("attributes") or {}
        return {
            "thing_name": payload.get("thingName"),
            "thing_type_name": payload.get("thingTypeName"),
            "thing_arn": payload.get("thingArn"),
            "thing_id": payload.get("thingId"),
            "default_client_id": payload.get("defaultClientId"),
            "billing_group_name": payload.get("billingGroupName"),
            "version": payload.get("version"),
            "attributes": attributes,
        }

    def _thing_group_payload_to_record(self, payload: dict) -> dict:
        properties = payload.get("thingGroupProperties") or {}
        return {
            "thing_group_name": payload.get("thingGroupName"),
            "thing_group_arn": payload.get("thingGroupArn"),
            "thing_group_id": payload.get("thingGroupId"),
            "version": payload.get("version"),
            "parent_group_name": payload.get("parentGroupName"),
            "root_to_parent_thing_groups": payload.get("rootToParentThingGroups", []),
            "properties": properties,
        }

    def _resolve_endpoint(self, config: dict) -> str:
        if config.get("host"):
            return str(config["host"])
        if self._iot_client is None:
            raise PermanentConnectionError("IoT control-plane client is not initialized")
        response, _meta = self.with_retry(lambda: self._iot_client.describe_endpoint(endpointType=config["endpoint_type"]))
        endpoint = str(response.get("endpointAddress") or "").strip()
        if not endpoint:
            raise PermanentConnectionError("AWS IoT returned an empty data endpoint")
        return endpoint

    def _build_clients(self, config: dict) -> None:
        sdk = self._load_aws_sdk()
        session_kwargs = self._build_session_kwargs(config)
        botocore_config = self._build_botocore_config(sdk, config)
        session = sdk["boto3"].Session(**session_kwargs)
        iot_client = session.client("iot", config=botocore_config)
        self._session = session
        self._iot_client = iot_client
        endpoint = self._resolve_endpoint(config)
        self._resolved_endpoint = endpoint
        self._iot_data_client = session.client("iot-data", endpoint_url=f"https://{endpoint}", config=botocore_config)
        self.client = self._iot_data_client

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            self.disconnect()
            self._config = normalized
            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy = RetryPolicy(
                max_retries=int(normalized["max_retries"]),
                total_time_budget_seconds=max(float(normalized["connect_timeout_seconds"]), 1.0),
            )
            self._last_connect_mode = "dry_run" if normalized.get("dry_run") else "live"

            provisional_host = normalized.get("host") or f"discover-via-{normalized['endpoint_type']}"
            self.source(
                host=provisional_host,
                source_type="aws_iot_core",
                vendor="aws",
                extra={
                    "region": normalized["region"],
                    "endpoint_type": normalized["endpoint_type"],
                    "thing_name": normalized.get("thing_name") or None,
                    "auth_mode": "profile" if normalized.get("profile") else "static_or_default_chain",
                },
            )
            log_event("info", "aws_iot_core_connect_start", connector=self.connector_id, source=self._last_source, config=AuthManager.redact(normalized))

            if normalized.get("dry_run"):
                self.connected = True
                self._resolved_endpoint = normalized.get("host") or "resolved-at-runtime"
                self._last_connect_details = {
                    "mode": "dry_run",
                    "connect_check": normalized["connect_check"],
                    "endpoint": self._resolved_endpoint,
                }
                self.source(
                    host=self._resolved_endpoint,
                    source_type="aws_iot_core",
                    vendor="aws",
                    extra={
                        "region": normalized["region"],
                        "endpoint_type": normalized["endpoint_type"],
                        "thing_name": normalized.get("thing_name") or None,
                        "auth_mode": "profile" if normalized.get("profile") else "static_or_default_chain",
                    },
                )
                return True

            self._build_clients(normalized)
            self.source(
                host=self._resolved_endpoint or provisional_host,
                source_type="aws_iot_core",
                vendor="aws",
                extra={
                    "region": normalized["region"],
                    "endpoint_type": normalized["endpoint_type"],
                    "thing_name": normalized.get("thing_name") or None,
                    "auth_mode": "profile" if normalized.get("profile") else "static_or_default_chain",
                },
            )

            if normalized["connect_check"] == "describe_endpoint":
                response, meta = self.with_retry(lambda: self._iot_client.describe_endpoint(endpointType=normalized["endpoint_type"]))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": normalized["connect_check"],
                    "endpoint": response.get("endpointAddress") or self._resolved_endpoint,
                    "retry": meta,
                }
            elif normalized["connect_check"] == "list_things":
                response, meta = self.with_retry(lambda: self._iot_client.list_things(maxResults=1))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": normalized["connect_check"],
                    "endpoint": self._resolved_endpoint,
                    "thing_count_sample": len(response.get("things", [])),
                    "retry": meta,
                }
            else:
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "none",
                    "endpoint": self._resolved_endpoint,
                }

            self.connected = True
            log_event("info", "aws_iot_core_connect_ok", connector=self.connector_id, source=self._last_source, details=self._last_connect_details)
            return True
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "aws_iot_core_connect_failed", connector=self.connector_id, source=self._last_source, error={"code": code, "message": message, "details": details})
            self.disconnect()
            self._last_connect_details = {"code": code, "message": message, "details": details}
            return False

    def _ensure_connected(self) -> None:
        if not self.connected or self._iot_client is None or (self._iot_data_client is None and not self._config.get("dry_run", False)):
            raise PermanentConnectionError("Not connected", details={"connected": self.connected})

    def _normalize_read_query(self, query: dict) -> Dict[str, Any]:
        normalized = dict(query or {})
        normalized["operation"] = str(normalized.get("operation") or normalized.get("mode") or "thing_shadow").strip().lower()
        if normalized["operation"] not in self.VALID_READ_OPERATIONS:
            raise ConfigError(f"operation must be one of {', '.join(sorted(self.VALID_READ_OPERATIONS))}")
        normalized["thing_name"] = str(normalized.get("thing_name") or self._config.get("thing_name") or "").strip()
        normalized["shadow_name"] = str(normalized.get("shadow_name") or self._config.get("shadow_name") or "").strip()
        normalized["thing_group_name"] = str(normalized.get("thing_group_name") or normalized.get("group_name") or "").strip()
        normalized["parse_json"] = bool(normalized.get("parse_json", True))
        normalized["dry_run"] = bool(normalized.get("dry_run", False))

        if normalized["operation"] in {"thing_shadow", "shadow", "named_shadow", "thing"} and not normalized["thing_name"]:
            raise ConfigError("thing_name is required for shadow and thing reads")
        if normalized["operation"] == "thing_group" and not normalized["thing_group_name"]:
            raise ConfigError("thing_group_name is required for thing_group reads")
        if normalized["operation"] == "named_shadow" and not normalized["shadow_name"]:
            raise ConfigError("shadow_name is required when operation=named_shadow")

        return normalized

    def _read_shadow_document(self, thing_name: str, shadow_name: str = "") -> tuple[dict, dict]:
        if self._iot_data_client is None:
            raise PermanentConnectionError("IoT data-plane client is not initialized")

        def _call():
            kwargs = {"thingName": thing_name}
            if shadow_name:
                kwargs["shadowName"] = shadow_name
            return self._iot_data_client.get_thing_shadow(**kwargs)

        response, meta = self.with_retry(_call)
        payload = response.get("payload")
        body = payload.read() if hasattr(payload, "read") else payload
        if isinstance(body, bytes):
            text = body.decode("utf-8")
        else:
            text = str(body)
        document = json.loads(text)
        return document, meta

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._resolved_endpoint or "unknown", source_type="aws_iot_core", vendor="aws")
        try:
            normalized = self._normalize_read_query(query)
            if normalized.get("dry_run"):
                if normalized["operation"] in {"thing_shadow", "shadow", "named_shadow"}:
                    record = self._shadow_payload_to_record(
                        {
                            "state": {"desired": {"targetTemp": 21}, "reported": {"targetTemp": 21, "connected": True}},
                            "metadata": {"reported": {"connected": {"timestamp": 1710000000}}},
                            "version": 7,
                            "timestamp": 1710000000,
                        },
                        normalized["thing_name"] or "demo-thing",
                        normalized.get("shadow_name", ""),
                    )
                elif normalized["operation"] == "thing":
                    record = self._thing_payload_to_record(
                        {
                            "thingName": normalized["thing_name"],
                            "thingArn": f"arn:aws:iot:{self._config.get('region', self.DEFAULT_REGION)}:123456789012:thing/{normalized['thing_name']}",
                            "thingId": "demo-id",
                            "thingTypeName": "machine",
                            "attributes": {"site": "lab", "line": "L1"},
                            "version": 3,
                        }
                    )
                else:
                    record = self._thing_group_payload_to_record(
                        {
                            "thingGroupName": normalized["thing_group_name"],
                            "thingGroupArn": f"arn:aws:iot:{self._config.get('region', self.DEFAULT_REGION)}:123456789012:thinggroup/{normalized['thing_group_name']}",
                            "thingGroupId": "demo-group-id",
                            "thingGroupProperties": {"thingGroupDescription": "demo group"},
                            "version": 2,
                        }
                    )
                return self.ok(
                    source,
                    "raw",
                    [record],
                    {
                        "mode": "dry_run",
                        "operation": normalized["operation"],
                        "thing_name": normalized.get("thing_name") or None,
                        "shadow_name": normalized.get("shadow_name") or None,
                        "thing_group_name": normalized.get("thing_group_name") or None,
                    },
                    time.time() - start,
                )

            self._ensure_connected()

            if normalized["operation"] in {"thing_shadow", "shadow", "named_shadow"}:
                shadow_name = normalized.get("shadow_name", "") if normalized["operation"] == "named_shadow" else normalized.get("shadow_name", "")
                document, meta = self._read_shadow_document(normalized["thing_name"], shadow_name)
                record = self._shadow_payload_to_record(document, normalized["thing_name"], shadow_name)
                return self.ok(
                    source,
                    "raw",
                    [record],
                    {
                        "operation": normalized["operation"],
                        "thing_name": normalized["thing_name"],
                        "shadow_name": shadow_name or None,
                        "retry": meta,
                        "endpoint": self._resolved_endpoint,
                    },
                    time.time() - start,
                )

            if normalized["operation"] == "thing":
                response, meta = self.with_retry(lambda: self._iot_client.describe_thing(thingName=normalized["thing_name"]))
                record = self._thing_payload_to_record(response)
                return self.ok(
                    source,
                    "raw",
                    [record],
                    {
                        "operation": "thing",
                        "thing_name": normalized["thing_name"],
                        "retry": meta,
                    },
                    time.time() - start,
                )

            response, meta = self.with_retry(lambda: self._iot_client.describe_thing_group(thingGroupName=normalized["thing_group_name"]))
            record = self._thing_group_payload_to_record(response)
            return self.ok(
                source,
                "raw",
                [record],
                {
                    "operation": "thing_group",
                    "thing_group_name": normalized["thing_group_name"],
                    "retry": meta,
                },
                time.time() - start,
            )
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(host=self._resolved_endpoint or "unknown", source_type="aws_iot_core", vendor="aws")
        try:
            if not self.connected:
                return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")

            records: List[dict] = [
                {
                    "test": "connectivity",
                    "mode": self._last_connect_mode,
                    "region": self._config.get("region", self.DEFAULT_REGION),
                    "endpoint": self._resolved_endpoint,
                    "connect_check": self._config.get("connect_check", self.DEFAULT_CONNECT_CHECK),
                }
            ]
            metadata: Dict[str, Any] = {
                "connected": True,
                "mode": self._last_connect_mode,
                "endpoint": self._resolved_endpoint,
                "region": self._config.get("region", self.DEFAULT_REGION),
                "connect_details": self._last_connect_details,
            }

            if self._last_connect_mode == "dry_run":
                return self.ok(source, "raw", records, metadata, time.time() - start)

            endpoint_response, endpoint_meta = self.with_retry(lambda: self._iot_client.describe_endpoint(endpointType=self._config.get("endpoint_type", self.DEFAULT_ENDPOINT_TYPE)))
            records.append(
                {
                    "test": "describe_endpoint",
                    "endpoint": endpoint_response.get("endpointAddress"),
                    "retry": endpoint_meta,
                }
            )
            metadata["describe_endpoint"] = {"endpoint": endpoint_response.get("endpointAddress"), "retry": endpoint_meta}

            thing_name = self._config.get("thing_name")
            if thing_name:
                shadows_response, shadow_meta = self.with_retry(lambda: self._iot_data_client.list_named_shadows_for_thing(thingName=thing_name, pageSize=25))
                records.append(
                    {
                        "test": "list_named_shadows_for_thing",
                        "thing_name": thing_name,
                        "shadow_names": shadows_response.get("results", []),
                        "retry": shadow_meta,
                    }
                )
                metadata["named_shadows"] = {"thing_name": thing_name, "count": len(shadows_response.get("results", [])), "retry": shadow_meta}

            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def discover(self) -> list:
        try:
            if self._config.get("dry_run"):
                thing_name = self._config.get("thing_name") or "demo-thing"
                return [
                    {"entity_type": "thing", "thing_name": thing_name, "attributes": {"site": "lab"}},
                    {"entity_type": "thing_group", "thing_group_name": "demo-group"},
                    {"entity_type": "named_shadow", "thing_name": thing_name, "shadow_name": self._config.get("shadow_name") or "telemetry"},
                ]

            self._ensure_connected()
            max_results = int(self._config.get("discover_max_results", 25))
            out: List[dict] = []

            things_response, _things_meta = self.with_retry(lambda: self._iot_client.list_things(maxResults=max_results))
            for item in things_response.get("things", [])[:max_results]:
                out.append(
                    {
                        "entity_type": "thing",
                        "thing_name": item.get("thingName"),
                        "thing_type_name": item.get("thingTypeName"),
                        "thing_arn": item.get("thingArn"),
                        "attributes": item.get("attributes") or {},
                        "version": item.get("version"),
                    }
                )

            if self._config.get("include_groups_in_discover", True):
                groups_response, _groups_meta = self.with_retry(lambda: self._iot_client.list_thing_groups(maxResults=max_results))
                for item in groups_response.get("thingGroups", [])[:max_results]:
                    out.append(
                        {
                            "entity_type": "thing_group",
                            "thing_group_name": item.get("groupName"),
                            "thing_group_arn": item.get("groupArn"),
                            "version": item.get("version"),
                        }
                    )

            if self._config.get("include_named_shadows_in_discover", True):
                candidate_things = []
                if self._config.get("thing_name"):
                    candidate_things.append(self._config["thing_name"])
                candidate_things.extend([item.get("thingName") for item in things_response.get("things", []) if item.get("thingName")])
                seen = set()
                for thing_name in candidate_things:
                    if thing_name in seen:
                        continue
                    seen.add(thing_name)
                    response, _meta = self.with_retry(lambda thing_name=thing_name: self._iot_data_client.list_named_shadows_for_thing(thingName=thing_name, pageSize=min(max_results, 100)))
                    for shadow_name in response.get("results", []):
                        out.append({"entity_type": "named_shadow", "thing_name": thing_name, "shadow_name": shadow_name})

            return out
        except Exception:
            return []

    def disconnect(self) -> None:
        self._session = None
        self._iot_client = None
        self._iot_data_client = None
        self._resolved_endpoint = None
        self._config = {}
        self._last_connect_mode = "live"
        super().disconnect()

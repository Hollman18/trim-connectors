from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from core.auth_manager import AuthManager
from core.base_connector import BaseConnector
from core.errors import AuthError, ConfigError, DiscoverError, PermanentConnectionError, ReadError, TransientConnectionError
from core.logging import log_event
from core.retry import RetryPolicy


class GooglePubSubConnector(BaseConnector):
    connector_id = "google_pubsub"
    auth_type = "credentials"
    category = "integrations"
    timeout_seconds = 20
    max_retries = 3

    DEFAULT_CONNECT_CHECK = "subscriptions"
    VALID_CONNECT_CHECKS = {"none", "topic", "subscription", "topics", "subscriptions"}
    VALID_READ_MODES = {"pull", "subscription", "topic"}
    VALID_DATA_ENCODINGS = {"auto", "utf8", "base64"}
    PUBSUB_SCOPE = "https://www.googleapis.com/auth/pubsub"

    def __init__(self) -> None:
        super().__init__()
        self.client = None
        self._publisher = None
        self._subscriber = None
        self._config: Dict[str, Any] = {}
        self._sdk: Optional[Dict[str, Any]] = None
        self._last_connect_mode = "live"
        self._last_connect_details: Dict[str, Any] = {}

    def connect(self, config: dict) -> bool:
        try:
            normalized = self._normalize_config(config)
            self.disconnect()
            self._config = normalized
            self.timeout_seconds = int(normalized["timeout_seconds"])
            self.retry_policy = RetryPolicy(
                max_retries=int(normalized["max_retries"]),
                base_delay_seconds=float(normalized["retry_base_delay_seconds"]),
                backoff_multiplier=float(normalized["retry_backoff_multiplier"]),
                max_delay_seconds=float(normalized["retry_max_delay_seconds"]),
                total_time_budget_seconds=float(normalized["retry_total_time_budget_seconds"]),
            )
            self._last_connect_mode = "dry_run" if normalized.get("dry_run") else "live"
            self.source(
                host=normalized.get("api_endpoint") or normalized.get("emulator_host") or "pubsub.googleapis.com",
                source_type="pubsub",
                vendor="google",
                extra={
                    "project_id": normalized["project_id"],
                    "topic": normalized.get("topic") or None,
                    "subscription": normalized.get("subscription") or None,
                    "auth_mode": normalized["auth_mode"],
                    "emulator": bool(normalized.get("emulator_host")),
                },
            )
            log_event("info", "google_pubsub.connect.start", connector=self.connector_id, source=self._last_source, config=self._sanitize_for_log(AuthManager.redact(normalized)))

            if normalized.get("dry_run"):
                self.connected = True
                self._last_connect_details = {
                    "mode": "dry_run",
                    "connect_check": normalized["connect_check"],
                    "project_id": normalized["project_id"],
                }
                return True

            self._sdk = self._load_google_sdk()
            credentials = self._build_credentials(normalized)
            client_options = self._build_client_options(normalized)
            self._publisher = self._sdk["pubsub_v1"].PublisherClient(credentials=credentials, client_options=client_options)
            self._subscriber = self._sdk["pubsub_v1"].SubscriberClient(credentials=credentials, client_options=client_options)
            self.client = {"publisher": self._publisher, "subscriber": self._subscriber}

            check = normalized["connect_check"]
            if check == "topic":
                topic_path = self._topic_path(normalized.get("topic"), normalized["project_id"])
                response, meta = self.with_retry(lambda: self._publisher.get_topic(request={"topic": topic_path}))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": check,
                    "topic": getattr(response, "name", topic_path),
                    "retry": meta,
                }
            elif check == "subscription":
                subscription_path = self._subscription_path(normalized.get("subscription"), normalized["project_id"])
                response, meta = self.with_retry(lambda: self._subscriber.get_subscription(request={"subscription": subscription_path}))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": check,
                    "subscription": getattr(response, "name", subscription_path),
                    "retry": meta,
                }
            elif check == "topics":
                response, meta = self.with_retry(lambda: list(self._publisher.list_topics(request={"project": self._project_path(normalized["project_id"]), "page_size": 1})))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": check,
                    "sample_count": len(response),
                    "retry": meta,
                }
            elif check == "subscriptions":
                response, meta = self.with_retry(lambda: list(self._subscriber.list_subscriptions(request={"project": self._project_path(normalized["project_id"]), "page_size": 1})))
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": check,
                    "sample_count": len(response),
                    "retry": meta,
                }
            else:
                self._last_connect_details = {
                    "mode": "live",
                    "connect_check": "none",
                    "project_id": normalized["project_id"],
                }

            self.connected = True
            log_event("info", "google_pubsub.connect.ok", connector=self.connector_id, source=self._last_source, details=self._last_connect_details)
            return True
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "google_pubsub.connect.failed", connector=self.connector_id, source=self._last_source, error={"code": code, "message": message, "details": details})
            self.disconnect()
            self._last_connect_details = {"code": code, "message": message, "details": details}
            return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="pubsub", vendor="google")
        try:
            normalized = self._normalize_read_query(query)
            mode = normalized["mode"]
            if normalized.get("dry_run"):
                records = self._dry_run_records(normalized)
                return self.ok(
                    source,
                    "raw",
                    records,
                    {
                        "mode": "dry_run",
                        "operation": mode,
                        "topic": normalized.get("topic") or None,
                        "subscription": normalized.get("subscription") or None,
                        "ack_messages": normalized.get("ack_messages", False),
                    },
                    time.time() - start,
                )

            self._ensure_connected()
            if mode == "pull":
                return self._read_pull(normalized, source, start)
            if mode == "subscription":
                return self._read_subscription(normalized, source, start)
            return self._read_topic(normalized, source, start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            log_event("error", "google_pubsub.read.failed", connector=self.connector_id, source=source, query=self._sanitize_for_log(query), error={"code": code, "message": message, "details": details})
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def test(self) -> dict:
        start = time.time()
        source = self._last_source or self.source(source_type="pubsub", vendor="google")
        try:
            if not self.connected:
                return self.fail(source, "Connection test failed", time.time() - start, code="connect_failed")

            records: List[dict] = [
                {
                    "test": "connectivity",
                    "mode": self._last_connect_mode,
                    "project_id": self._config.get("project_id"),
                    "topic": self._config.get("topic") or None,
                    "subscription": self._config.get("subscription") or None,
                    "connect_check": self._config.get("connect_check", self.DEFAULT_CONNECT_CHECK),
                }
            ]
            metadata: Dict[str, Any] = {
                "connected": True,
                "mode": self._last_connect_mode,
                "connect_details": self._last_connect_details,
            }

            if self._last_connect_mode == "dry_run":
                return self.ok(source, "raw", records, metadata, time.time() - start)

            project_path = self._project_path(self._config["project_id"])
            topics, topic_meta = self.with_retry(lambda: list(self._publisher.list_topics(request={"project": project_path, "page_size": 1})))
            subs, sub_meta = self.with_retry(lambda: list(self._subscriber.list_subscriptions(request={"project": project_path, "page_size": 1})))
            records.append({"test": "list_topics", "sample_count": len(topics), "retry": topic_meta})
            records.append({"test": "list_subscriptions", "sample_count": len(subs), "retry": sub_meta})
            metadata["topics"] = {"sample_count": len(topics), "retry": topic_meta}
            metadata["subscriptions"] = {"sample_count": len(subs), "retry": sub_meta}

            if self._config.get("topic"):
                topic_path = self._topic_path(self._config["topic"], self._config["project_id"])
                topic_obj, meta = self.with_retry(lambda: self._publisher.get_topic(request={"topic": topic_path}))
                records.append({"test": "get_topic", "topic": getattr(topic_obj, "name", topic_path), "retry": meta})
            if self._config.get("subscription"):
                sub_path = self._subscription_path(self._config["subscription"], self._config["project_id"])
                sub_obj, meta = self.with_retry(lambda: self._subscriber.get_subscription(request={"subscription": sub_path}))
                records.append({"test": "get_subscription", "subscription": getattr(sub_obj, "name", sub_path), "retry": meta})

            return self.ok(source, "raw", records, metadata, time.time() - start)
        except Exception as exc:
            code, message, details = self._classify_exception(exc)
            return self.fail(source, message, time.time() - start, code=code, details=details)

    def discover(self) -> list:
        try:
            if not self.connected:
                return [{"hint": "Connect first to enumerate topics and subscriptions."}]
            project_id = self._config.get("project_id")
            scope = {
                "entity_type": "scope",
                "project_id": project_id,
                "configured_topic": self._config.get("topic") or None,
                "configured_subscription": self._config.get("subscription") or None,
                "connect_check": self._config.get("connect_check", self.DEFAULT_CONNECT_CHECK),
                "mode": self._last_connect_mode,
            }
            if self._config.get("dry_run"):
                topic = self._config.get("topic") or f"projects/{self._config.get('project_id', 'demo-project')}/topics/demo-topic"
                subscription = self._config.get("subscription") or f"projects/{self._config.get('project_id', 'demo-project')}/subscriptions/demo-subscription"
                return [
                    scope,
                    {"entity_type": "topic", "name": topic, "project_id": self._config.get("project_id")},
                    {"entity_type": "subscription", "name": subscription, "topic": topic, "project_id": self._config.get("project_id")},
                ]

            self._ensure_connected()
            project_id = self._config["project_id"]
            project_path = self._project_path(project_id)
            max_results = int(self._config.get("discover_max_results", 50))
            include_topic_details = bool(self._config.get("include_topic_details", True))
            include_subscription_details = bool(self._config.get("include_subscription_details", True))
            include_topic_subscriptions = bool(self._config.get("include_topic_subscriptions", True))
            out: List[dict] = [scope]

            topics, topic_meta = self.with_retry(lambda: list(self._publisher.list_topics(request={"project": project_path, "page_size": max_results})))
            subscriptions, sub_meta = self.with_retry(lambda: list(self._subscriber.list_subscriptions(request={"project": project_path, "page_size": max_results})))
            out.append({
                "entity_type": "inventory_summary",
                "project_id": project_id,
                "topics_returned": min(len(topics), max_results),
                "subscriptions_returned": min(len(subscriptions), max_results),
                "discover_max_results": max_results,
                "topic_retry": topic_meta,
                "subscription_retry": sub_meta,
            })

            for topic in topics[:max_results]:
                item = {"entity_type": "topic", "name": getattr(topic, "name", None), "project_id": project_id}
                if include_topic_details:
                    item.update(self._topic_to_record(topic))
                out.append(item)

            for subscription in subscriptions[:max_results]:
                item = {"entity_type": "subscription", "name": getattr(subscription, "name", None), "project_id": project_id}
                if include_subscription_details:
                    item.update(self._subscription_to_record(subscription))
                out.append(item)

            if include_topic_subscriptions:
                candidate_topics = []
                if self._config.get("topic"):
                    candidate_topics.append(self._topic_path(self._config["topic"], project_id))
                candidate_topics.extend([getattr(topic, "name", None) for topic in topics if getattr(topic, "name", None)])
                seen = set()
                relationship_count = 0
                for topic_name in candidate_topics:
                    if not topic_name or topic_name in seen:
                        continue
                    seen.add(topic_name)
                    linked, _meta = self.with_retry(lambda topic_name=topic_name: list(self._subscriber.list_topic_subscriptions(request={"topic": topic_name, "page_size": max_results})))
                    for sub_name in linked[:max_results]:
                        if relationship_count >= max_results:
                            out.append({
                                "entity_type": "topic_subscription_notice",
                                "project_id": project_id,
                                "message": f"topic_subscription discovery limited to first {max_results} relationships",
                            })
                            return out
                        out.append({"entity_type": "topic_subscription", "topic": topic_name, "subscription": str(sub_name), "project_id": project_id})
                        relationship_count += 1

            return out
        except Exception as exc:
            log_event("error", "google_pubsub.discover.failed", connector=self.connector_id, error=str(exc), source=self._last_source)
            raise DiscoverError(str(exc), details={"source": self._last_source})

    def disconnect(self) -> None:
        self._publisher = None
        self._subscriber = None
        self._sdk = None
        self._config = {}
        self._last_connect_mode = "live"
        self._last_connect_details = {}
        super().disconnect()

    def _read_pull(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        subscription_path = self._subscription_path(query.get("subscription"), self._config["project_id"])
        max_messages = int(query.get("max_messages", self._config.get("pull_max_messages", 10)))
        ack_messages = bool(query.get("ack_messages", self._config.get("ack_messages", False)))
        timeout_seconds = float(query.get("timeout_seconds", self._config.get("read_timeout_seconds", self.timeout_seconds)))

        response, meta = self.with_retry(
            lambda: self._subscriber.pull(
                request={"subscription": subscription_path, "max_messages": max_messages},
                timeout=timeout_seconds,
            )
        )
        received = list(getattr(response, "received_messages", []) or [])
        records = [self._received_message_to_record(item, query["data_encoding"]) for item in received]
        acked_count = 0
        if ack_messages and received:
            ack_ids = [item.ack_id for item in received if getattr(item, "ack_id", None)]
            if ack_ids:
                _ack_result, _ack_retry = self.with_retry(lambda: self._subscriber.acknowledge(request={"subscription": subscription_path, "ack_ids": ack_ids}))
                acked_count = len(ack_ids)

        metadata = {
            "operation": "pull",
            "subscription": subscription_path,
            "returned_count": len(records),
            "acked_count": acked_count,
            "retry": meta,
            "max_messages": max_messages,
            "timeout_seconds": timeout_seconds,
            "ack_messages": ack_messages,
            "data_encoding": query["data_encoding"],
        }
        if not records:
            return self.partial(
                source,
                "raw",
                [],
                metadata,
                time.time() - start,
                error={
                    "code": "read_empty",
                    "message": "Pub/Sub pull returned no messages",
                    "details": metadata,
                },
            )
        if len(records) < max_messages:
            return self.partial(
                source,
                "raw",
                records,
                metadata,
                time.time() - start,
                error={
                    "code": "read_partial",
                    "message": "Pub/Sub pull returned fewer messages than requested",
                    "details": {"requested": max_messages, "returned": len(records), "subscription": subscription_path},
                },
            )
        return self.ok(source, "raw", records, metadata, time.time() - start)

    def _read_subscription(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        subscription_path = self._subscription_path(query.get("subscription"), self._config["project_id"])
        response, meta = self.with_retry(lambda: self._subscriber.get_subscription(request={"subscription": subscription_path}))
        return self.ok(source, "raw", [self._subscription_to_record(response)], {"operation": "subscription", "subscription": subscription_path, "retry": meta}, time.time() - start)

    def _read_topic(self, query: Dict[str, Any], source: Dict[str, Any], start: float) -> dict:
        topic_path = self._topic_path(query.get("topic"), self._config["project_id"])
        response, meta = self.with_retry(lambda: self._publisher.get_topic(request={"topic": topic_path}))
        return self.ok(source, "raw", [self._topic_to_record(response)], {"operation": "topic", "topic": topic_path, "retry": meta}, time.time() - start)

    def _ensure_connected(self) -> None:
        if not self.connected or self._publisher is None or self._subscriber is None:
            raise PermanentConnectionError("Not connected", details={"connected": self.connected})

    def _normalize_config(self, config: dict) -> Dict[str, Any]:
        normalized = dict(AuthManager.resolve_config(config or {}))
        normalized["project_id"] = str(normalized.get("project_id") or "").strip()
        normalized["topic"] = str(normalized.get("topic") or "").strip()
        normalized["subscription"] = str(normalized.get("subscription") or "").strip()
        normalized["auth_mode"] = str(normalized.get("auth_mode") or self._infer_auth_mode(normalized)).strip().lower()
        normalized["service_account_json_path"] = str(normalized.get("service_account_json_path") or normalized.get("service_account_file") or "").strip()
        normalized["api_endpoint"] = str(normalized.get("api_endpoint") or "").strip()
        normalized["emulator_host"] = str(normalized.get("emulator_host") or os.getenv("PUBSUB_EMULATOR_HOST") or "").strip()
        normalized["connect_check"] = str(normalized.get("connect_check") or self.DEFAULT_CONNECT_CHECK).strip().lower()
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["timeout_seconds"] = self._coerce_int(normalized.get("timeout_seconds", self.timeout_seconds), field="timeout_seconds", minimum=1)
        normalized["connect_timeout_seconds"] = self._coerce_float(normalized.get("connect_timeout_seconds", normalized["timeout_seconds"]), field="connect_timeout_seconds", minimum=0.001)
        normalized["read_timeout_seconds"] = self._coerce_float(normalized.get("read_timeout_seconds", normalized["timeout_seconds"]), field="read_timeout_seconds", minimum=0.001)
        normalized["max_retries"] = self._coerce_int(normalized.get("max_retries", self.max_retries), field="max_retries", minimum=0)
        normalized["retry_base_delay_seconds"] = self._coerce_float(normalized.get("retry_base_delay_seconds", 0.5), field="retry_base_delay_seconds", minimum=0.0)
        normalized["retry_backoff_multiplier"] = self._coerce_float(normalized.get("retry_backoff_multiplier", 2.0), field="retry_backoff_multiplier", minimum=1.0)
        normalized["retry_max_delay_seconds"] = self._coerce_float(normalized.get("retry_max_delay_seconds", 4.0), field="retry_max_delay_seconds", minimum=0.0)
        normalized["retry_total_time_budget_seconds"] = self._coerce_float(normalized.get("retry_total_time_budget_seconds", max(normalized["connect_timeout_seconds"], normalized["read_timeout_seconds"])), field="retry_total_time_budget_seconds", minimum=0.001)
        normalized["pull_max_messages"] = self._coerce_int(normalized.get("pull_max_messages", 10), field="pull_max_messages", minimum=1)
        normalized["ack_messages"] = self._coerce_bool(normalized.get("ack_messages", False), field="ack_messages")
        normalized["data_encoding"] = str(normalized.get("data_encoding") or "auto").strip().lower()
        normalized["discover_max_results"] = self._coerce_int(normalized.get("discover_max_results", 50), field="discover_max_results", minimum=1)
        normalized["include_topic_subscriptions"] = self._coerce_bool(normalized.get("include_topic_subscriptions", True), field="include_topic_subscriptions")
        normalized["include_subscription_details"] = self._coerce_bool(normalized.get("include_subscription_details", True), field="include_subscription_details")
        normalized["include_topic_details"] = self._coerce_bool(normalized.get("include_topic_details", True), field="include_topic_details")

        if not normalized["project_id"]:
            raise ConfigError("project_id is required")
        if normalized["connect_check"] not in self.VALID_CONNECT_CHECKS:
            raise ConfigError(f"connect_check must be one of {', '.join(sorted(self.VALID_CONNECT_CHECKS))}")
        if normalized["data_encoding"] not in self.VALID_DATA_ENCODINGS:
            raise ConfigError(f"data_encoding must be one of {', '.join(sorted(self.VALID_DATA_ENCODINGS))}")
        if normalized["auth_mode"] not in {"adc", "service_account_file", "service_account_info"}:
            raise ConfigError("auth_mode must be adc, service_account_file or service_account_info")
        if normalized["auth_mode"] == "service_account_file" and not normalized["service_account_json_path"]:
            raise AuthError("service_account_json_path is required when auth_mode=service_account_file")
        if normalized["auth_mode"] == "service_account_info" and not normalized.get("service_account_info"):
            raise AuthError("service_account_info is required when auth_mode=service_account_info")
        if normalized["connect_check"] == "topic" and not normalized["topic"]:
            raise ConfigError("topic is required when connect_check=topic")
        if normalized["connect_check"] == "subscription" and not normalized["subscription"]:
            raise ConfigError("subscription is required when connect_check=subscription")
        return normalized

    def _normalize_read_query(self, query: dict) -> Dict[str, Any]:
        normalized = dict(query or {})
        normalized["mode"] = str(normalized.get("mode") or ("pull" if self._config.get("subscription") else "topic" if self._config.get("topic") else "pull")).strip().lower()
        normalized["topic"] = str(normalized.get("topic") or self._config.get("topic") or "").strip()
        normalized["subscription"] = str(normalized.get("subscription") or self._config.get("subscription") or "").strip()
        normalized["max_messages"] = self._coerce_int(normalized.get("max_messages", self._config.get("pull_max_messages", 10)), field="max_messages", minimum=1)
        normalized["ack_messages"] = self._coerce_bool(normalized.get("ack_messages", self._config.get("ack_messages", False)), field="ack_messages")
        normalized["dry_run"] = self._coerce_bool(normalized.get("dry_run", False), field="dry_run")
        normalized["data_encoding"] = str(normalized.get("data_encoding") or self._config.get("data_encoding") or "auto").strip().lower()
        if normalized["mode"] not in self.VALID_READ_MODES:
            raise ConfigError(f"mode must be one of {', '.join(sorted(self.VALID_READ_MODES))}")
        if normalized["data_encoding"] not in self.VALID_DATA_ENCODINGS:
            raise ConfigError(f"data_encoding must be one of {', '.join(sorted(self.VALID_DATA_ENCODINGS))}")
        if normalized["mode"] == "pull" and not normalized["subscription"]:
            raise ConfigError("subscription is required when mode=pull")
        if normalized["mode"] == "subscription" and not normalized["subscription"]:
            raise ConfigError("subscription is required when mode=subscription")
        if normalized["mode"] == "topic" and not normalized["topic"]:
            raise ConfigError("topic is required when mode=topic")
        return normalized

    def _infer_auth_mode(self, config: Dict[str, Any]) -> str:
        if config.get("service_account_json_path") or config.get("service_account_file"):
            return "service_account_file"
        if config.get("service_account_info"):
            return "service_account_info"
        return "adc"

    def _build_credentials(self, config: Dict[str, Any]):
        if config.get("emulator_host"):
            return None
        sdk = self._sdk or self._load_google_sdk()
        service_account = sdk["service_account"]
        if config["auth_mode"] == "service_account_file":
            return service_account.Credentials.from_service_account_file(config["service_account_json_path"], scopes=[self.PUBSUB_SCOPE])
        if config["auth_mode"] == "service_account_info":
            info = config["service_account_info"]
            if isinstance(info, str):
                try:
                    info = json.loads(info)
                except json.JSONDecodeError as exc:
                    raise ConfigError("service_account_info must be a dict or JSON object string") from exc
            if not isinstance(info, dict):
                raise ConfigError("service_account_info must be a dict or JSON object string")
            return service_account.Credentials.from_service_account_info(info, scopes=[self.PUBSUB_SCOPE])
        return None

    def _build_client_options(self, config: Dict[str, Any]):
        endpoint = config.get("api_endpoint") or config.get("emulator_host") or None
        if not endpoint:
            return None
        client_options_cls = (self._sdk or self._load_google_sdk())["ClientOptions"]
        return client_options_cls(api_endpoint=endpoint)

    def _load_google_sdk(self) -> Dict[str, Any]:
        try:
            from google.api_core.client_options import ClientOptions  # type: ignore
            from google.api_core import exceptions as google_exceptions  # type: ignore
            from google.cloud import pubsub_v1  # type: ignore
            from google.oauth2 import service_account  # type: ignore
        except Exception as exc:  # pragma: no cover
            raise PermanentConnectionError(
                "google-cloud-pubsub is not installed; install requirements/integrations.txt to enable google_pubsub",
                details={"error": str(exc)},
            ) from exc
        return {
            "ClientOptions": ClientOptions,
            "google_exceptions": google_exceptions,
            "pubsub_v1": pubsub_v1,
            "service_account": service_account,
        }

    def _classify_exception(self, exc: Exception) -> tuple[str, str, dict]:
        details = getattr(exc, "details", {}) or {}
        if isinstance(exc, (ConfigError, AuthError, PermanentConnectionError, TransientConnectionError, ReadError, DiscoverError)):
            return exc.code, str(exc), details

        name = exc.__class__.__name__
        message = str(exc) or name
        lowered = name.lower()
        auth_names = {"unauthenticated", "permissiondenied", "forbidden", "defaultcredentialserror", "refresherror"}
        transient_names = {"deadlineexceeded", "serviceunavailable", "toomanyrequests", "internalservererror", "retryerror", "gatewaytimeout"}
        config_names = {"invalidargument", "badrequest", "failedprecondition"}
        read_names = {"notfound"}
        if lowered in auth_names:
            return "auth_error", message, details
        if lowered in transient_names:
            return "transient_connection_error", message, details
        if lowered in config_names:
            return "config_error", message, details
        if lowered in read_names:
            return "read_error", message, details
        if "credential" in lowered or "permission" in lowered or "unauth" in lowered:
            return "auth_error", message, details
        if "notfound" in lowered or "not found" in message.lower():
            return "read_error", message, details
        return getattr(exc, "code", "exception"), message, details

    def _topic_path(self, topic: str, project_id: str) -> str:
        if not topic:
            raise ConfigError("topic is required")
        topic = str(topic).strip()
        if topic.startswith("projects/"):
            return topic
        if self._publisher is not None:
            return self._publisher.topic_path(project_id, topic)
        return f"projects/{project_id}/topics/{topic}"

    def _subscription_path(self, subscription: str, project_id: str) -> str:
        if not subscription:
            raise ConfigError("subscription is required")
        subscription = str(subscription).strip()
        if subscription.startswith("projects/"):
            return subscription
        if self._subscriber is not None:
            return self._subscriber.subscription_path(project_id, subscription)
        return f"projects/{project_id}/subscriptions/{subscription}"

    def _project_path(self, project_id: str) -> str:
        return f"projects/{project_id}"

    def _topic_to_record(self, topic: Any) -> Dict[str, Any]:
        return {
            "name": getattr(topic, "name", None),
            "kms_key_name": getattr(topic, "kms_key_name", None),
            "message_storage_policy": self._to_native(getattr(topic, "message_storage_policy", None)),
            "labels": self._to_native(getattr(topic, "labels", None)) or {},
            "satisfies_pzs": getattr(topic, "satisfies_pzs", None),
            "schema_settings": self._to_native(getattr(topic, "schema_settings", None)),
        }

    def _subscription_to_record(self, subscription: Any) -> Dict[str, Any]:
        return {
            "name": getattr(subscription, "name", None),
            "topic": getattr(subscription, "topic", None),
            "ack_deadline_seconds": getattr(subscription, "ack_deadline_seconds", None),
            "retain_acked_messages": getattr(subscription, "retain_acked_messages", None),
            "message_retention_duration": self._to_native(getattr(subscription, "message_retention_duration", None)),
            "expiration_policy": self._to_native(getattr(subscription, "expiration_policy", None)),
            "filter": getattr(subscription, "filter", None),
            "labels": self._to_native(getattr(subscription, "labels", None)) or {},
            "enable_exactly_once_delivery": getattr(subscription, "enable_exactly_once_delivery", None),
            "enable_message_ordering": getattr(subscription, "enable_message_ordering", None),
            "dead_letter_policy": self._to_native(getattr(subscription, "dead_letter_policy", None)),
            "retry_policy": self._to_native(getattr(subscription, "retry_policy", None)),
            "detached": getattr(subscription, "detached", None),
        }

    def _received_message_to_record(self, received_message: Any, data_encoding: str) -> Dict[str, Any]:
        message = getattr(received_message, "message", None)
        payload = getattr(message, "data", b"") if message is not None else b""
        return {
            "ack_id": getattr(received_message, "ack_id", None),
            "message_id": getattr(message, "message_id", None),
            "ordering_key": getattr(message, "ordering_key", None),
            "publish_time": self._timestamp_to_iso(getattr(message, "publish_time", None)),
            "attributes": dict(getattr(message, "attributes", {}) or {}),
            "data": self._decode_message_data(payload, data_encoding),
            "data_encoding": self._effective_encoding(payload, data_encoding),
            "size_bytes": len(payload or b""),
        }

    def _dry_run_records(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        if query["mode"] == "pull":
            return [{
                "ack_id": "dry-run-ack-id",
                "message_id": "dry-run-message-id",
                "ordering_key": "",
                "publish_time": "2026-04-20T00:00:00Z",
                "attributes": {"source": "dry-run"},
                "data": "hello from google_pubsub dry-run",
                "data_encoding": "utf8",
                "size_bytes": 28,
            }]
        if query["mode"] == "subscription":
            return [{
                "name": self._subscription_path(query["subscription"], self._config.get("project_id", "demo-project")),
                "topic": self._topic_path(self._config.get("topic") or "demo-topic", self._config.get("project_id", "demo-project")),
                "ack_deadline_seconds": 10,
                "retain_acked_messages": False,
                "labels": {"env": "dry-run"},
            }]
        return [{
            "name": self._topic_path(query["topic"], self._config.get("project_id", "demo-project")),
            "labels": {"env": "dry-run"},
            "kms_key_name": None,
        }]

    def _decode_message_data(self, payload: Any, data_encoding: str) -> str:
        if payload is None:
            payload = b""
        if isinstance(payload, str):
            return payload
        raw = bytes(payload)
        encoding = self._effective_encoding(raw, data_encoding)
        if encoding == "utf8":
            return raw.decode("utf-8")
        return raw.hex() if data_encoding == "hex" else __import__("base64").b64encode(raw).decode("ascii")

    def _effective_encoding(self, payload: bytes, data_encoding: str) -> str:
        if data_encoding == "utf8":
            return "utf8"
        if data_encoding == "base64":
            return "base64"
        try:
            payload.decode("utf-8")
            return "utf8"
        except Exception:
            return "base64"

    def _timestamp_to_iso(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        seconds = getattr(value, "seconds", None)
        nanos = getattr(value, "nanos", 0) or 0
        if seconds is not None:
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(seconds) + float(nanos) / 1_000_000_000))
        if hasattr(value, "ToDatetime"):
            dt = value.ToDatetime()
            if hasattr(dt, "isoformat"):
                return dt.isoformat().replace("+00:00", "Z")
        return str(value)

    def _to_native(self, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, dict):
            return {k: self._to_native(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self._to_native(v) for v in value]
        if hasattr(value, "items"):
            try:
                return {k: self._to_native(v) for k, v in value.items()}
            except Exception:
                pass
        if hasattr(value, "__dict__"):
            return {k: self._to_native(v) for k, v in value.__dict__.items() if not k.startswith("_")}
        return str(value)

    def _sanitize_for_log(self, value: Any, *, key_name: str = "") -> Any:
        lowered = str(key_name).lower()
        if isinstance(value, dict):
            return {k: self._sanitize_for_log(v, key_name=k) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_for_log(v, key_name=key_name) for v in value]
        if any(marker in lowered for marker in ("secret", "credential", "token", "private_key")):
            return "***" if value not in (None, "") else value
        if lowered == "service_account_info":
            if value in (None, ""):
                return value
            if isinstance(value, str):
                try:
                    parsed = json.loads(value)
                except Exception:
                    return "***"
                return self._sanitize_for_log(parsed, key_name=lowered)
            return self._sanitize_for_log(value, key_name=lowered)
        return value

    def _coerce_bool(self, value: Any, *, field: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
        if isinstance(value, (int, float)):
            return bool(value)
        raise ConfigError(f"{field} must be a boolean")

    def _coerce_int(self, value: Any, *, field: str, minimum: Optional[int] = None) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be an integer") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

    def _coerce_float(self, value: Any, *, field: str, minimum: Optional[float] = None) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{field} must be a number") from exc
        if minimum is not None and parsed < minimum:
            raise ConfigError(f"{field} must be >= {minimum}")
        return parsed

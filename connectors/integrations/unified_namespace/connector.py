from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from connectors.ot.mqtt.connector import MQTTConnector
from core.errors import ConfigError


class UnifiedNamespaceConnector(MQTTConnector):
    connector_id = "unified_namespace"
    auth_type = "credentials"
    category = "integrations"

    DEFAULT_TAXONOMY_LEVELS = ["site", "area", "line", "cell", "asset", "data_type"]
    DEFAULT_NAMESPACE_ROOTS = ["uns"]
    MAX_DISCOVERED_TOPICS = 500

    def __init__(self) -> None:
        super().__init__()
        self._uns_config: Dict[str, Any] = {}

    def _normalize_uns_config(self, config: dict) -> Dict[str, Any]:
        normalized = self._normalize_config(config)
        uns = dict(normalized)
        uns["namespace_mode"] = str(uns.get("namespace_mode", "mqtt_topic_taxonomy")).strip().lower()
        if uns["namespace_mode"] != "mqtt_topic_taxonomy":
            raise ConfigError("namespace_mode must be mqtt_topic_taxonomy")

        taxonomy_levels = uns.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS)
        if not isinstance(taxonomy_levels, list) or not taxonomy_levels:
            raise ConfigError("taxonomy_levels must be a non-empty list")
        normalized_levels: List[str] = []
        seen = set()
        for item in taxonomy_levels:
            level = str(item).strip()
            if not level:
                raise ConfigError("taxonomy_levels entries must not be empty")
            if level in seen:
                raise ConfigError("taxonomy_levels entries must be unique")
            if any(ch in level for ch in "/+#"):
                raise ConfigError("taxonomy_levels entries must not contain MQTT separators or wildcards")
            normalized_levels.append(level)
            seen.add(level)
        uns["taxonomy_levels"] = normalized_levels

        namespace_roots = uns.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS)
        if isinstance(namespace_roots, str):
            namespace_roots = [namespace_roots]
        if not isinstance(namespace_roots, list) or not namespace_roots:
            raise ConfigError("namespace_roots must be a non-empty list or string")
        normalized_roots = []
        for item in namespace_roots:
            root = str(item).strip().strip("/")
            if not root:
                raise ConfigError("namespace_roots entries must not be empty")
            if any(ch in root for ch in "+#"):
                raise ConfigError("namespace_roots entries must not contain MQTT wildcards")
            normalized_roots.append(root)
        uns["namespace_roots"] = normalized_roots

        uns["topic_separator"] = str(uns.get("topic_separator", "/"))
        if uns["topic_separator"] != "/":
            raise ConfigError("topic_separator must be '/' for MQTT topics")

        uns["allow_sys_topics"] = bool(uns.get("allow_sys_topics", False))
        uns["default_qos"] = int(uns.get("default_qos", 0))
        if uns["default_qos"] < 0 or uns["default_qos"] > 2:
            raise ConfigError("default_qos must be between 0 and 2")

        uns["discovery_timeout_seconds"] = float(uns.get("discovery_timeout_seconds", uns.get("read_timeout_seconds", self.timeout_seconds)))
        if uns["discovery_timeout_seconds"] <= 0:
            raise ConfigError("discovery_timeout_seconds must be > 0")

        uns["max_discovered_topics"] = int(uns.get("max_discovered_topics", 100))
        if uns["max_discovered_topics"] <= 0 or uns["max_discovered_topics"] > self.MAX_DISCOVERED_TOPICS:
            raise ConfigError(f"max_discovered_topics must be between 1 and {self.MAX_DISCOVERED_TOPICS}")

        discovery_topics = uns.get("discovery_topics")
        if discovery_topics in (None, ""):
            discovery_topics = [f"{root}/#" for root in normalized_roots]
        elif isinstance(discovery_topics, str):
            discovery_topics = [discovery_topics]
        if not isinstance(discovery_topics, list) or not discovery_topics:
            raise ConfigError("discovery_topics must be a non-empty list or string")
        uns["discovery_topics"] = discovery_topics
        self._normalize_topics({"topics": discovery_topics, "qos": uns["default_qos"]})

        uns["default_selectors"] = self._normalize_selector_map(uns.get("default_selectors", {}), normalized_levels)
        uns["include_descendants"] = bool(uns.get("include_descendants", False))
        return uns

    def _normalize_selector_map(self, selectors: Any, taxonomy_levels: List[str]) -> Dict[str, str]:
        if selectors in (None, ""):
            selectors = {}
        if not isinstance(selectors, dict):
            raise ConfigError("default_selectors/levels must be an object")
        normalized: Dict[str, str] = {}
        for key, value in selectors.items():
            name = str(key).strip()
            if name not in taxonomy_levels and name != "namespace_root":
                raise ConfigError(f"Unknown UNS selector: {name}")
            text = str(value).strip()
            if not text:
                raise ConfigError(f"Selector {name} must not be empty")
            if "/" in text or "\x00" in text:
                raise ConfigError(f"Selector {name} must not contain topic separators or NUL bytes")
            if "#" in text and text != "#":
                raise ConfigError(f"Selector {name} can only use # by itself")
            if "+" in text and text != "+":
                raise ConfigError(f"Selector {name} can only use + by itself")
            normalized[name] = text
        return normalized

    def _normalize_uns_query(self, query: dict) -> Dict[str, Any]:
        if not isinstance(query, dict):
            raise ConfigError("query must be an object")
        normalized = dict(query)
        taxonomy_levels = list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS))
        selector_map = dict(self._uns_config.get("default_selectors", {}))
        selector_input = query.get("levels", {})
        if selector_input not in (None, ""):
            selector_map.update(self._normalize_selector_map(selector_input, taxonomy_levels))

        aliases = {
            "measurement": "data_type",
            "datatype": "data_type",
            "type": "data_type",
        }
        for level in taxonomy_levels + ["namespace_root"] + list(aliases.keys()):
            if level in query and query.get(level) not in (None, ""):
                selector_key = aliases.get(level, level)
                selector_map.update(self._normalize_selector_map({selector_key: query[level]}, taxonomy_levels))

        include_descendants = query.get("include_descendants", self._uns_config.get("include_descendants", False))
        if not isinstance(include_descendants, bool):
            raise ConfigError("include_descendants must be a boolean")
        selector_map["include_descendants"] = include_descendants

        if "topic" not in normalized and "topics" not in normalized:
            built_topics = self._build_topic_filters(selector_map)
            if not built_topics:
                raise ConfigError("topic/topics or at least one UNS selector/configured namespace root is required")
            normalized["topics"] = built_topics
            normalized.setdefault("qos", int(self._uns_config.get("default_qos", 0)))

        tail_segments = query.get("tail_segments", [])
        if tail_segments not in (None, ""):
            if not isinstance(tail_segments, list):
                raise ConfigError("tail_segments must be a list")
            normalized["tail_segments"] = [self._normalize_segment(item, "tail_segments") for item in tail_segments]
            if "topic" in normalized:
                normalized["topic"] = self._append_segments(str(normalized["topic"]), normalized["tail_segments"])
            elif "topics" in normalized:
                expanded_topics = []
                for item in normalized["topics"]:
                    if isinstance(item, str):
                        expanded_topics.append(self._append_segments(item, normalized["tail_segments"]))
                    else:
                        expanded_topics.append({**item, "topic": self._append_segments(str(item.get("topic", "")), normalized["tail_segments"])})
                normalized["topics"] = expanded_topics

        normalized["uns_selector_map"] = selector_map
        return normalized

    def _normalize_segment(self, value: Any, field_name: str) -> str:
        text = str(value).strip()
        if not text:
            raise ConfigError(f"{field_name} entries must not be empty")
        if "/" in text or "\x00" in text:
            raise ConfigError(f"{field_name} entries must not contain topic separators or NUL bytes")
        if "#" in text and text != "#":
            raise ConfigError(f"{field_name} entries can only use # by itself")
        if "+" in text and text != "+":
            raise ConfigError(f"{field_name} entries can only use + by itself")
        return text

    def _append_segments(self, topic: str, segments: List[str]) -> str:
        base = str(topic).rstrip("/")
        extra = "/".join(segments)
        return f"{base}/{extra}" if extra else base

    def _build_topic_filters(self, selectors: Dict[str, str]) -> List[dict]:
        taxonomy_levels = list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS))
        namespace_roots = list(self._uns_config.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS))
        chosen_root = selectors.get("namespace_root")
        if chosen_root in (None, ""):
            roots = namespace_roots
        else:
            roots = [chosen_root]
        topics = []
        for root in roots:
            parts = [root]
            multi_level_tail = False
            for level in taxonomy_levels:
                value = selectors.get(level, "+")
                parts.append(value)
                if value == "#":
                    multi_level_tail = True
                    break
            if not multi_level_tail:
                include_descendants = selectors.get("include_descendants")
                if include_descendants is True:
                    parts.append("#")
            topics.append({"topic": "/".join(parts), "qos": int(self._uns_config.get("default_qos", 0))})
        return topics

    def _parse_topic(self, topic: str) -> Dict[str, Any]:
        topic = str(topic or "")
        parts = topic.split("/") if topic else []
        taxonomy_levels = list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS))
        namespace: Dict[str, Any] = {
            "namespace_mode": self._uns_config.get("namespace_mode", "mqtt_topic_taxonomy"),
            "topic": topic,
            "matches_taxonomy": False,
            "namespace_root": None,
            "levels": {},
            "extra_segments": [],
        }
        if not parts:
            return namespace
        namespace["namespace_root"] = parts[0]
        if topic.startswith("$") and not self._uns_config.get("allow_sys_topics", False):
            return namespace
        configured_roots = set(self._uns_config.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS))
        if not topic.startswith("$") and configured_roots and parts[0] not in configured_roots:
            return namespace
        for index, level in enumerate(taxonomy_levels, start=1):
            namespace["levels"][level] = parts[index] if index < len(parts) else None
        extra_start = 1 + len(taxonomy_levels)
        namespace["extra_segments"] = parts[extra_start:] if len(parts) > extra_start else []
        namespace["matches_taxonomy"] = len(parts) >= 1
        return namespace

    def connect(self, config: dict) -> bool:
        try:
            uns_config = self._normalize_uns_config(config)
            self._uns_config = uns_config
            return super().connect(uns_config)
        except Exception:
            return False

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source()
        try:
            normalized_query = self._normalize_uns_query(query)
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "exception"), details=getattr(exc, "details", {}))
        payload = super().read(normalized_query)
        if payload.get("status") in {"ok", "partial"}:
            parsed = 0
            unmatched = 0
            for record in payload.get("data", {}).get("records", []):
                namespace = self._parse_topic(record.get("topic", ""))
                record["namespace"] = namespace
                if namespace.get("matches_taxonomy"):
                    parsed += 1
                else:
                    unmatched += 1
            metadata = payload.setdefault("data", {}).setdefault("metadata", {})
            metadata["namespace_mode"] = self._uns_config.get("namespace_mode", "mqtt_topic_taxonomy")
            metadata["taxonomy_levels"] = list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS))
            metadata["namespace_roots"] = list(self._uns_config.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS))
            metadata["uns_selector_map"] = dict(normalized_query.get("uns_selector_map", {}))
            metadata["include_descendants"] = bool(normalized_query.get("uns_selector_map", {}).get("include_descendants", False))
            metadata["parsed_namespace_records"] = parsed
            metadata["unmatched_namespace_records"] = unmatched
            metadata["scope"] = "bounded_mqtt_subscription"
        return payload

    def test(self) -> dict:
        payload = super().test()
        if payload.get("status") == "ok" and payload.get("data", {}).get("records"):
            payload["data"]["records"][0]["namespace_mode"] = self._uns_config.get("namespace_mode", "mqtt_topic_taxonomy")
            payload["data"]["records"][0]["taxonomy_levels"] = list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS))
            payload["data"]["records"][0]["namespace_roots"] = list(self._uns_config.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS))
            payload["data"]["records"][0]["discovery_topics"] = list(self._uns_config.get("discovery_topics", []))
            payload["data"]["records"][0]["allow_sys_topics"] = bool(self._uns_config.get("allow_sys_topics", False))
            payload["data"]["records"][0]["include_descendants"] = bool(self._uns_config.get("include_descendants", False))
            payload["data"]["metadata"]["scope"] = "connectivity_only"
            payload["data"]["metadata"]["namespace_mode"] = self._uns_config.get("namespace_mode", "mqtt_topic_taxonomy")
        return payload

    def discover(self) -> list:
        if self._last_connect_mode == "dry_run":
            return [
                {
                    "mode": "dry_run",
                    "namespace_mode": self._uns_config.get("namespace_mode", "mqtt_topic_taxonomy"),
                    "taxonomy_levels": list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS)),
                    "namespace_roots": list(self._uns_config.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS)),
                    "discovery_topics": list(self._uns_config.get("discovery_topics", [])),
                    "allow_sys_topics": bool(self._uns_config.get("allow_sys_topics", False)),
                    "include_descendants": bool(self._uns_config.get("include_descendants", False)),
                    "scope": "simulated",
                    "note": "Dry-run discover returns configured namespace shape only; it does not inspect a broker.",
                }
            ]

        if not self.connected or not self.client:
            return [
                {
                    "mode": "offline",
                    "scope": "advisory",
                    "note": "Connect first to inspect live UNS traffic. Without a live broker this connector can only validate taxonomy rules and build topic filters.",
                }
            ]

        start = time.time()
        topics = [(str(item), int(self._uns_config.get("default_qos", 0))) for item in self._uns_config.get("discovery_topics", [])]
        timeout_seconds = float(self._uns_config.get("discovery_timeout_seconds", self.timeout_seconds))
        max_topics = int(self._uns_config.get("max_discovered_topics", 100))
        self._drain_messages()
        self._subscribe_event.clear()
        self._last_subscribe_error = None
        self._active_subscription = topics
        result = self.client.subscribe(topics)
        if isinstance(result, tuple) and result and result[0] != 0:
            return [{"mode": "live", "scope": "discovery", "error": "subscribe_failed", "topics": [t for t, _q in topics]}]
        if not self._subscribe_event.wait(timeout=timeout_seconds):
            self._unsubscribe_topics(topics)
            return [{"mode": "live", "scope": "discovery", "error": "subscribe_timeout", "topics": [t for t, _q in topics]}]
        if self._last_subscribe_error:
            self._unsubscribe_topics(topics)
            return [{"mode": "live", "scope": "discovery", "error": self._last_subscribe_error}]

        discovered = []
        seen = set()
        deadline = time.time() + timeout_seconds
        try:
            while len(discovered) < max_topics and time.time() < deadline:
                remaining = max(0.01, deadline - time.time())
                try:
                    message = self._message_queue.get(timeout=remaining)
                except Exception:
                    break
                topic = str(getattr(message, "topic", ""))
                if topic in seen:
                    continue
                if topic.startswith("$") and not self._uns_config.get("allow_sys_topics", False):
                    continue
                seen.add(topic)
                namespace = self._parse_topic(topic)
                discovered.append(
                    {
                        "topic": topic,
                        "namespace": namespace,
                        "qos": int(getattr(message, "qos", 0)),
                        "retain": bool(getattr(message, "retain", False)),
                        "sampled_at": self.now_iso(),
                    }
                )
        finally:
            self._unsubscribe_topics(topics)

        elapsed = round(time.time() - start, 3)
        return [
            {
                "mode": "live",
                "scope": "bounded_topic_sampling",
                "discovery_topics": [t for t, _q in topics],
                "taxonomy_levels": list(self._uns_config.get("taxonomy_levels", self.DEFAULT_TAXONOMY_LEVELS)),
                "namespace_roots": list(self._uns_config.get("namespace_roots", self.DEFAULT_NAMESPACE_ROOTS)),
                "allow_sys_topics": bool(self._uns_config.get("allow_sys_topics", False)),
                "include_descendants": bool(self._uns_config.get("include_descendants", False)),
                "sample_window_seconds": timeout_seconds,
                "elapsed_seconds": elapsed,
                "max_discovered_topics": max_topics,
                "unique_topics": len(discovered),
                "topics": discovered,
                "note": "Discovery samples only topics observed during the bounded subscription window; it is not an authoritative broker catalog.",
            }
        ]

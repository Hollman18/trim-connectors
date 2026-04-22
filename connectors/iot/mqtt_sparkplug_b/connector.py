from __future__ import annotations

import base64
import struct
import time
from typing import Any, Dict, List, Optional, Tuple

from connectors.ot.mqtt.connector import MQTTConnector
from core.errors import ConfigError


class MqttSparkplugBConnector(MQTTConnector):
    connector_id = "mqtt_sparkplug_b"
    auth_type = "credentials"
    category = "iot"

    DEFAULT_NAMESPACE = "spBv1.0"
    DEFAULT_READ_MESSAGE_TYPES = ["NBIRTH", "DBIRTH", "NDATA", "DDATA"]
    DEFAULT_DISCOVERY_MESSAGE_TYPES = ["NBIRTH", "DBIRTH", "NDATA", "DDATA", "NDEATH", "DDEATH"]
    VALID_MESSAGE_TYPES = {"NBIRTH", "DBIRTH", "NDATA", "DDATA", "NDEATH", "DDEATH", "NCMD", "DCMD", "STATE"}
    NODE_MESSAGE_TYPES = {"NBIRTH", "NDATA", "NDEATH", "NCMD"}
    DEVICE_MESSAGE_TYPES = {"DBIRTH", "DDATA", "DDEATH", "DCMD"}
    DEFAULT_STATE_TOPIC_PREFIX = "STATE"
    MAX_DISCOVERED_ENTITIES = 500
    DATA_TYPE_NAMES = {
        0: "Unknown",
        1: "Int8",
        2: "Int16",
        3: "Int32",
        4: "Int64",
        5: "UInt8",
        6: "UInt16",
        7: "UInt32",
        8: "UInt64",
        9: "Float",
        10: "Double",
        11: "Boolean",
        12: "String",
        13: "DateTime",
        14: "Text",
        15: "UUID",
        16: "DataSet",
        17: "Bytes",
        18: "File",
        19: "Template",
        20: "PropertySet",
        21: "PropertySetList",
        22: "Int8Array",
        23: "Int16Array",
        24: "Int32Array",
        25: "Int64Array",
        26: "UInt8Array",
        27: "UInt16Array",
        28: "UInt32Array",
        29: "UInt64Array",
        30: "FloatArray",
        31: "DoubleArray",
        32: "BooleanArray",
        33: "StringArray",
        34: "DateTimeArray",
    }

    def __init__(self) -> None:
        super().__init__()
        self._spb_config: Dict[str, Any] = {}

    def _normalize_message_types(self, value: Any, *, field_name: str, default: List[str]) -> List[str]:
        if value in (None, ""):
            value = list(default)
        elif isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if not isinstance(value, list) or not value:
            raise ConfigError(f"{field_name} must be a non-empty list or comma-separated string")
        normalized: List[str] = []
        seen = set()
        for item in value:
            message_type = str(item).strip().upper()
            if message_type not in self.VALID_MESSAGE_TYPES:
                raise ConfigError(f"Unsupported Sparkplug message type: {message_type}")
            if message_type in seen:
                continue
            normalized.append(message_type)
            seen.add(message_type)
        return normalized

    def _normalize_identifier(self, value: Any, field_name: str, *, allow_wildcards: bool = True) -> Optional[str]:
        if value in (None, ""):
            return None
        text = str(value).strip().strip("/")
        if not text:
            raise ConfigError(f"{field_name} must not be empty")
        if "\x00" in text or "/" in text:
            raise ConfigError(f"{field_name} must not contain topic separators or NUL bytes")
        if not allow_wildcards and text in {"+", "#"}:
            raise ConfigError(f"{field_name} does not allow MQTT wildcards")
        if "#" in text and text != "#":
            raise ConfigError(f"{field_name} can only use # by itself")
        if "+" in text and text != "+":
            raise ConfigError(f"{field_name} can only use + by itself")
        return text

    def _normalize_spb_config(self, config: dict) -> Dict[str, Any]:
        normalized = self._normalize_config(config)
        spb = dict(normalized)
        spb["namespace"] = self._normalize_identifier(spb.get("namespace", self.DEFAULT_NAMESPACE), "namespace", allow_wildcards=False)
        spb["group_id"] = self._normalize_identifier(spb.get("group_id"), "group_id")
        spb["edge_node_id"] = self._normalize_identifier(spb.get("edge_node_id"), "edge_node_id")
        spb["device_id"] = self._normalize_identifier(spb.get("device_id"), "device_id")
        spb["scada_host_id"] = self._normalize_identifier(spb.get("scada_host_id"), "scada_host_id")
        spb["read_message_types"] = self._normalize_message_types(
            spb.get("read_message_types"), field_name="read_message_types", default=self.DEFAULT_READ_MESSAGE_TYPES
        )
        spb["discovery_message_types"] = self._normalize_message_types(
            spb.get("discovery_message_types"), field_name="discovery_message_types", default=self.DEFAULT_DISCOVERY_MESSAGE_TYPES
        )
        spb["include_state_topic"] = bool(spb.get("include_state_topic", False))
        spb["state_topic_prefix"] = self._normalize_identifier(
            spb.get("state_topic_prefix", self.DEFAULT_STATE_TOPIC_PREFIX), "state_topic_prefix", allow_wildcards=False
        )
        spb["protobuf_decode_mode"] = str(spb.get("protobuf_decode_mode", "auto")).strip().lower()
        if spb["protobuf_decode_mode"] not in {"auto", "manual", "binary", "base64", "hex"}:
            raise ConfigError("protobuf_decode_mode must be one of auto, manual, binary, base64, hex")
        spb["discovery_timeout_seconds"] = float(spb.get("discovery_timeout_seconds", spb.get("read_timeout_seconds", self.timeout_seconds)))
        if spb["discovery_timeout_seconds"] <= 0:
            raise ConfigError("discovery_timeout_seconds must be > 0")
        spb["max_discovered_entities"] = int(spb.get("max_discovered_entities", 100))
        if spb["max_discovered_entities"] <= 0 or spb["max_discovered_entities"] > self.MAX_DISCOVERED_ENTITIES:
            raise ConfigError(f"max_discovered_entities must be between 1 and {self.MAX_DISCOVERED_ENTITIES}")
        return spb

    def _normalize_query(self, query: dict) -> Dict[str, Any]:
        if not isinstance(query, dict):
            raise ConfigError("query must be an object")
        normalized = dict(query)
        normalized["namespace"] = self._normalize_identifier(query.get("namespace", self._spb_config.get("namespace")), "namespace", allow_wildcards=False)
        normalized["group_id"] = self._normalize_identifier(query.get("group_id", self._spb_config.get("group_id")), "group_id")
        normalized["edge_node_id"] = self._normalize_identifier(query.get("edge_node_id", self._spb_config.get("edge_node_id")), "edge_node_id")
        normalized["device_id"] = self._normalize_identifier(query.get("device_id", self._spb_config.get("device_id")), "device_id")
        normalized["scada_host_id"] = self._normalize_identifier(query.get("scada_host_id", self._spb_config.get("scada_host_id")), "scada_host_id")
        normalized["message_types"] = self._normalize_message_types(
            query.get("message_types", self._spb_config.get("read_message_types", self.DEFAULT_READ_MESSAGE_TYPES)),
            field_name="message_types",
            default=self.DEFAULT_READ_MESSAGE_TYPES,
        )
        normalized["include_state_topic"] = bool(query.get("include_state_topic", self._spb_config.get("include_state_topic", False)))
        normalized["protobuf_decode_mode"] = str(query.get("protobuf_decode_mode", self._spb_config.get("protobuf_decode_mode", "auto"))).strip().lower()
        if normalized["protobuf_decode_mode"] not in {"auto", "manual", "binary", "base64", "hex"}:
            raise ConfigError("protobuf_decode_mode must be one of auto, manual, binary, base64, hex")
        if "topic" not in normalized and "topics" not in normalized:
            normalized["topics"] = self._build_topics(
                namespace=normalized["namespace"] or self.DEFAULT_NAMESPACE,
                group_id=normalized.get("group_id"),
                edge_node_id=normalized.get("edge_node_id"),
                device_id=normalized.get("device_id"),
                scada_host_id=normalized.get("scada_host_id"),
                message_types=normalized.get("message_types", []),
                include_state_topic=normalized.get("include_state_topic", False),
                qos=int(normalized.get("qos", self._spb_config.get("default_qos", 0))),
            )
        normalized.setdefault("qos", int(self._spb_config.get("default_qos", 0)))
        return normalized

    def _build_topics(
        self,
        *,
        namespace: str,
        group_id: Optional[str],
        edge_node_id: Optional[str],
        device_id: Optional[str],
        scada_host_id: Optional[str],
        message_types: List[str],
        include_state_topic: bool,
        qos: int,
    ) -> List[dict]:
        group = group_id or "+"
        node = edge_node_id or "+"
        device = device_id or "+"
        topics: List[dict] = []
        for message_type in message_types:
            if message_type == "STATE":
                continue
            if message_type in self.NODE_MESSAGE_TYPES:
                topics.append({"topic": f"{namespace}/{group}/{message_type}/{node}", "qos": qos})
            elif message_type in self.DEVICE_MESSAGE_TYPES:
                topics.append({"topic": f"{namespace}/{group}/{message_type}/{node}/{device}", "qos": qos})
        if include_state_topic or "STATE" in message_types:
            topics.append({"topic": f"{self._spb_config.get('state_topic_prefix', self.DEFAULT_STATE_TOPIC_PREFIX)}/{scada_host_id or '+'}", "qos": qos})
        if not topics:
            raise ConfigError("No Sparkplug topics could be derived from the supplied query/config")
        return topics

    def _parse_topic(self, topic: str) -> Dict[str, Any]:
        topic = str(topic or "")
        parts = topic.split("/") if topic else []
        state_prefix = self._spb_config.get("state_topic_prefix", self.DEFAULT_STATE_TOPIC_PREFIX)
        parsed: Dict[str, Any] = {
            "topic": topic,
            "matches_sparkplug": False,
            "namespace": None,
            "group_id": None,
            "message_type": None,
            "edge_node_id": None,
            "device_id": None,
            "entity_type": None,
            "is_state_topic": False,
            "state_topic_prefix": state_prefix,
            "scada_host_id": None,
            "segments": parts,
        }
        if len(parts) == 2 and parts[0] == state_prefix:
            parsed.update(
                {
                    "matches_sparkplug": True,
                    "is_state_topic": True,
                    "message_type": "STATE",
                    "entity_type": "state",
                    "scada_host_id": parts[1],
                }
            )
            return parsed
        if len(parts) not in {4, 5}:
            return parsed
        namespace, group_id, message_type, edge_node_id = parts[:4]
        device_id = parts[4] if len(parts) == 5 else None
        message_type = str(message_type).upper()
        if message_type not in self.VALID_MESSAGE_TYPES - {"STATE"}:
            return parsed
        if message_type in self.NODE_MESSAGE_TYPES and len(parts) != 4:
            return parsed
        if message_type in self.DEVICE_MESSAGE_TYPES and len(parts) != 5:
            return parsed
        parsed.update(
            {
                "matches_sparkplug": True,
                "namespace": namespace,
                "group_id": group_id,
                "message_type": message_type,
                "edge_node_id": edge_node_id,
                "device_id": device_id,
                "entity_type": "device" if device_id is not None else "edge_node",
            }
        )
        return parsed

    def _read_varint(self, payload: bytes, offset: int) -> Tuple[int, int]:
        shift = 0
        value = 0
        while offset < len(payload):
            byte = payload[offset]
            offset += 1
            value |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                return value, offset
            shift += 7
            if shift > 70:
                raise ValueError("protobuf varint too long")
        raise ValueError("unexpected end of protobuf varint")

    def _read_length_delimited(self, payload: bytes, offset: int) -> Tuple[bytes, int]:
        size, offset = self._read_varint(payload, offset)
        end = offset + size
        if end > len(payload):
            raise ValueError("unexpected end of protobuf length-delimited field")
        return payload[offset:end], end

    def _decode_stringish(self, payload: bytes) -> Any:
        try:
            return payload.decode("utf-8")
        except UnicodeDecodeError:
            return {
                "base64": base64.b64encode(payload).decode("ascii"),
                "size_bytes": len(payload),
            }

    def _decode_metadata(self, payload: bytes) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        offset = 0
        while offset < len(payload):
            key, offset = self._read_varint(payload, offset)
            field = key >> 3
            wire = key & 0x07
            if wire == 0:
                value, offset = self._read_varint(payload, offset)
                if field == 1:
                    result["is_multi_part"] = bool(value)
                elif field == 3:
                    result["size"] = value
                elif field == 4:
                    result["seq"] = value
                else:
                    result[f"field_{field}"] = value
            elif wire == 2:
                chunk, offset = self._read_length_delimited(payload, offset)
                if field == 2:
                    result["content_type"] = self._decode_stringish(chunk)
                elif field == 5:
                    result["file_name"] = self._decode_stringish(chunk)
                elif field == 6:
                    result["file_type"] = self._decode_stringish(chunk)
                elif field == 7:
                    result["md5"] = self._decode_stringish(chunk)
                elif field == 8:
                    result["description"] = self._decode_stringish(chunk)
                else:
                    result[f"field_{field}"] = self._decode_stringish(chunk)
            else:
                raise ValueError(f"Unsupported MetaData wire type {wire}")
        return result

    def _decode_metric(self, payload: bytes) -> Dict[str, Any]:
        metric: Dict[str, Any] = {"datatype": None, "datatype_code": None, "value": None}
        offset = 0
        while offset < len(payload):
            key, offset = self._read_varint(payload, offset)
            field = key >> 3
            wire = key & 0x07
            if wire == 0:
                value, offset = self._read_varint(payload, offset)
                if field == 2:
                    metric["alias"] = value
                elif field == 3:
                    metric["timestamp"] = value
                elif field == 4:
                    metric["datatype_code"] = value
                    metric["datatype"] = self.DATA_TYPE_NAMES.get(value, f"Unknown({value})")
                elif field == 5:
                    metric["is_historical"] = bool(value)
                elif field == 6:
                    metric["is_transient"] = bool(value)
                elif field == 7:
                    metric["is_null"] = bool(value)
                elif field == 10:
                    metric["value"] = value
                elif field == 11:
                    metric["value"] = value
                elif field == 14:
                    metric["value"] = bool(value)
                else:
                    metric[f"field_{field}"] = value
            elif wire == 1:
                raw = payload[offset:offset + 8]
                if len(raw) != 8:
                    raise ValueError("unexpected end of protobuf fixed64")
                offset += 8
                value = struct.unpack("<d", raw)[0]
                if field == 13:
                    metric["value"] = value
                else:
                    metric[f"field_{field}"] = value
            elif wire == 5:
                raw = payload[offset:offset + 4]
                if len(raw) != 4:
                    raise ValueError("unexpected end of protobuf fixed32")
                offset += 4
                value = struct.unpack("<f", raw)[0]
                if field == 12:
                    metric["value"] = value
                else:
                    metric[f"field_{field}"] = value
            elif wire == 2:
                chunk, offset = self._read_length_delimited(payload, offset)
                if field == 1:
                    metric["name"] = self._decode_stringish(chunk)
                elif field == 8:
                    metric["metadata"] = self._decode_metadata(chunk)
                elif field == 15:
                    metric["value"] = self._decode_stringish(chunk)
                elif field == 16:
                    metric["value"] = {
                        "base64": base64.b64encode(chunk).decode("ascii"),
                        "size_bytes": len(chunk),
                    }
                elif field == 17:
                    metric["value"] = {"message_type": "DataSet", "size_bytes": len(chunk)}
                elif field == 18:
                    metric["value"] = {"message_type": "Template", "size_bytes": len(chunk)}
                elif field == 9:
                    metric["properties"] = {"message_type": "PropertySet", "size_bytes": len(chunk)}
                else:
                    metric[f"field_{field}"] = {"size_bytes": len(chunk)}
            else:
                raise ValueError(f"Unsupported Metric wire type {wire}")
        return metric

    def _decode_sparkplug_payload(self, payload: bytes, *, decode_mode: str) -> Tuple[Any, str]:
        mode = str(decode_mode or "auto").lower()
        if mode == "hex":
            return payload.hex(), "hex"
        if mode == "base64":
            return base64.b64encode(payload).decode("ascii"), "base64"
        if mode == "binary":
            return {
                "base64": base64.b64encode(payload).decode("ascii"),
                "size_bytes": len(payload),
                "decoded": False,
            }, "binary"

        result: Dict[str, Any] = {"metrics": [], "decoded": True, "decoder": "manual_proto_subset"}
        offset = 0
        while offset < len(payload):
            key, offset = self._read_varint(payload, offset)
            field = key >> 3
            wire = key & 0x07
            if wire == 0:
                value, offset = self._read_varint(payload, offset)
                if field == 1:
                    result["timestamp"] = value
                elif field == 3:
                    result["seq"] = value
                else:
                    result[f"field_{field}"] = value
            elif wire == 2:
                chunk, offset = self._read_length_delimited(payload, offset)
                if field == 2:
                    result["metrics"].append(self._decode_metric(chunk))
                elif field == 4:
                    result["uuid"] = self._decode_stringish(chunk)
                elif field == 5:
                    result["body"] = {
                        "base64": base64.b64encode(chunk).decode("ascii"),
                        "size_bytes": len(chunk),
                    }
                else:
                    result[f"field_{field}"] = {"size_bytes": len(chunk)}
            else:
                raise ValueError(f"Unsupported Payload wire type {wire}")
        result["metric_count"] = len(result["metrics"])
        return result, "sparkplug_b"

    def _message_to_record(self, message: Any, query: dict) -> dict:
        topic = str(getattr(message, "topic", ""))
        parsed_topic = self._parse_topic(topic)
        payload_bytes = bytes(getattr(message, "payload", b""))
        if parsed_topic.get("matches_sparkplug"):
            decode_mode = str(query.get("protobuf_decode_mode", self._spb_config.get("protobuf_decode_mode", "auto"))).lower()
            try:
                payload, payload_type = self._decode_sparkplug_payload(payload_bytes, decode_mode=decode_mode)
            except Exception as exc:
                payload = {
                    "decoded": False,
                    "decode_error": str(exc),
                    "base64": base64.b64encode(payload_bytes).decode("ascii"),
                    "size_bytes": len(payload_bytes),
                }
                payload_type = "binary"
            record = {
                "topic": topic,
                "qos": int(getattr(message, "qos", 0)),
                "retain": bool(getattr(message, "retain", False)),
                "duplicate": bool(getattr(message, "dup", False)),
                "mid": getattr(message, "mid", None),
                "payload": payload,
                "payload_type": payload_type,
                "payload_size_bytes": len(payload_bytes),
                "received_at": self.now_iso(),
                "sparkplug": parsed_topic,
            }
            if payload_type == "sparkplug_b" and isinstance(payload, dict):
                record["sparkplug"]["metric_count"] = int(payload.get("metric_count", 0))
                record["sparkplug"]["seq"] = payload.get("seq")
                record["sparkplug"]["timestamp"] = payload.get("timestamp")
            return record
        return super()._message_to_record(message, query)

    def connect(self, config: dict) -> bool:
        try:
            self._spb_config = self._normalize_spb_config(config)
            return super().connect(self._spb_config)
        except Exception:
            return False

    def _dry_run_record(self, normalized_query: Dict[str, Any]) -> dict:
        topic_entry = normalized_query.get("topics", [{"topic": normalized_query.get("topic", "spBv1.0/demo/DDATA/edge-01/device-01"), "qos": 0}])[0]
        topic = topic_entry["topic"] if isinstance(topic_entry, dict) else str(topic_entry)
        parsed_topic = self._parse_topic(topic)
        payload = {
            "decoded": True,
            "decoder": "dry_run_sample",
            "timestamp": 1710000000000,
            "seq": 1,
            "metric_count": 1,
            "metrics": [
                {
                    "name": "Demo/Temperature",
                    "alias": 1,
                    "datatype_code": 9,
                    "datatype": "Float",
                    "value": 21.5,
                }
            ],
        }
        parsed_topic["metric_count"] = 1
        parsed_topic["seq"] = 1
        parsed_topic["timestamp"] = 1710000000000
        return {
            "topic": topic,
            "qos": int(topic_entry.get("qos", normalized_query.get("qos", 0))) if isinstance(topic_entry, dict) else int(normalized_query.get("qos", 0)),
            "retain": False,
            "duplicate": False,
            "mid": 1,
            "payload": payload,
            "payload_type": "sparkplug_b",
            "payload_size_bytes": 0,
            "received_at": self.now_iso(),
            "sparkplug": parsed_topic,
        }

    def read(self, query: dict) -> dict:
        start = time.time()
        source = self._last_source or self.source()
        try:
            normalized_query = self._normalize_query(query)
        except Exception as exc:
            return self.fail(source, str(exc), time.time() - start, code=getattr(exc, "code", "exception"), details=getattr(exc, "details", {}))

        if normalized_query.get("dry_run", False):
            record = self._dry_run_record(normalized_query)
            topics = normalized_query.get("topics")
            if topics is None:
                topics = [{"topic": normalized_query.get("topic"), "qos": int(normalized_query.get("qos", 0))}]
            return self.ok(
                source,
                "raw",
                [record],
                {
                    "mode": "dry_run",
                    "topics": topics,
                    "namespace": normalized_query.get("namespace") or self._spb_config.get("namespace", self.DEFAULT_NAMESPACE),
                    "group_id": normalized_query.get("group_id"),
                    "edge_node_id": normalized_query.get("edge_node_id"),
                    "device_id": normalized_query.get("device_id"),
                    "message_types": list(normalized_query.get("message_types", [])),
                    "include_state_topic": bool(normalized_query.get("include_state_topic", False)),
                    "requested_max_messages": int(normalized_query.get("max_messages", 1)),
                    "received_messages": 1,
                    "read_timeout_seconds": float(normalized_query.get("read_timeout_seconds", self._read_timeout_seconds)),
                    "sparkplug_records": 1,
                    "unmatched_records": 0,
                    "decoded_metric_total": int(record.get("sparkplug", {}).get("metric_count", 0)),
                    "observed_entities": 1,
                    "scope": "sparkplug_topic_validation_and_sample_payload",
                },
                time.time() - start,
            )

        payload = super().read(normalized_query)
        if payload.get("status") in {"ok", "partial"}:
            metadata = payload.setdefault("data", {}).setdefault("metadata", {})
            sparkplug_records = 0
            unmatched_records = 0
            metric_total = 0
            entity_keys = set()
            for record in payload.get("data", {}).get("records", []):
                if "sparkplug" not in record:
                    record["sparkplug"] = self._parse_topic(record.get("topic", ""))
                if record["sparkplug"].get("matches_sparkplug"):
                    sparkplug_records += 1
                    entity_keys.add(
                        (
                            record["sparkplug"].get("group_id"),
                            record["sparkplug"].get("edge_node_id"),
                            record["sparkplug"].get("device_id"),
                        )
                    )
                    metric_total += int(record["sparkplug"].get("metric_count") or 0)
                else:
                    unmatched_records += 1
            metadata["namespace"] = normalized_query.get("namespace") or self._spb_config.get("namespace", self.DEFAULT_NAMESPACE)
            metadata["message_types"] = list(normalized_query.get("message_types", []))
            metadata["include_state_topic"] = bool(normalized_query.get("include_state_topic", False))
            metadata["sparkplug_records"] = sparkplug_records
            metadata["unmatched_records"] = unmatched_records
            metadata["decoded_metric_total"] = metric_total
            metadata["observed_entities"] = len(entity_keys)
            metadata["scope"] = "bounded_sparkplug_subscription"
        return payload

    def test(self) -> dict:
        payload = super().test()
        if payload.get("status") == "ok" and payload.get("data", {}).get("records"):
            record = payload["data"]["records"][0]
            record["namespace"] = self._spb_config.get("namespace", self.DEFAULT_NAMESPACE)
            record["read_message_types"] = list(self._spb_config.get("read_message_types", self.DEFAULT_READ_MESSAGE_TYPES))
            record["discovery_message_types"] = list(self._spb_config.get("discovery_message_types", self.DEFAULT_DISCOVERY_MESSAGE_TYPES))
            record["include_state_topic"] = bool(self._spb_config.get("include_state_topic", False))
            record["protobuf_decode_mode"] = self._spb_config.get("protobuf_decode_mode", "auto")
            payload["data"]["metadata"]["scope"] = "connectivity_only"
            payload["data"]["metadata"]["namespace"] = self._spb_config.get("namespace", self.DEFAULT_NAMESPACE)
            payload["data"]["metadata"]["state_topic_prefix"] = self._spb_config.get("state_topic_prefix", self.DEFAULT_STATE_TOPIC_PREFIX)
        return payload

    def discover(self) -> list:
        if self._last_connect_mode == "dry_run":
            topics = self._build_topics(
                namespace=self._spb_config.get("namespace", self.DEFAULT_NAMESPACE),
                group_id=self._spb_config.get("group_id"),
                edge_node_id=self._spb_config.get("edge_node_id"),
                device_id=self._spb_config.get("device_id"),
                scada_host_id=self._spb_config.get("scada_host_id"),
                message_types=list(self._spb_config.get("discovery_message_types", self.DEFAULT_DISCOVERY_MESSAGE_TYPES)),
                include_state_topic=bool(self._spb_config.get("include_state_topic", False)),
                qos=int(self._spb_config.get("default_qos", 0)),
            )
            return [
                {
                    "mode": "dry_run",
                    "namespace": self._spb_config.get("namespace", self.DEFAULT_NAMESPACE),
                    "discovery_message_types": list(self._spb_config.get("discovery_message_types", self.DEFAULT_DISCOVERY_MESSAGE_TYPES)),
                    "topics": topics,
                    "include_state_topic": bool(self._spb_config.get("include_state_topic", False)),
                    "state_topic_prefix": self._spb_config.get("state_topic_prefix", self.DEFAULT_STATE_TOPIC_PREFIX),
                    "max_discovered_entities": int(self._spb_config.get("max_discovered_entities", 100)),
                    "scope": "simulated",
                    "note": "Dry-run discover validates the Sparkplug topic plan only; it does not inspect a live broker or real protobuf payloads.",
                }
            ]

        if not self.connected or not self.client:
            return [
                {
                    "mode": "offline",
                    "scope": "advisory",
                    "note": "Connect first to sample live Sparkplug traffic. Without a live broker this connector can only validate topics and locally decode observed payload bytes.",
                }
            ]

        start = time.time()
        topics = self._build_topics(
            namespace=self._spb_config.get("namespace", self.DEFAULT_NAMESPACE),
            group_id=self._spb_config.get("group_id"),
            edge_node_id=self._spb_config.get("edge_node_id"),
            device_id=self._spb_config.get("device_id"),
            scada_host_id=self._spb_config.get("scada_host_id"),
            message_types=list(self._spb_config.get("discovery_message_types", self.DEFAULT_DISCOVERY_MESSAGE_TYPES)),
            include_state_topic=bool(self._spb_config.get("include_state_topic", False)),
            qos=int(self._spb_config.get("default_qos", 0)),
        )
        topic_pairs = [(item["topic"], int(item.get("qos", 0))) for item in topics]
        timeout_seconds = float(self._spb_config.get("discovery_timeout_seconds", self.timeout_seconds))
        max_entities = int(self._spb_config.get("max_discovered_entities", 100))
        self._drain_messages()
        self._subscribe_event.clear()
        self._last_subscribe_error = None
        self._active_subscription = topic_pairs
        result = self.client.subscribe(topic_pairs)
        if isinstance(result, tuple) and result and result[0] != 0:
            return [{"mode": "live", "scope": "discovery", "error": "subscribe_failed", "topics": [item["topic"] for item in topics]}]
        if not self._subscribe_event.wait(timeout=timeout_seconds):
            self._unsubscribe_topics(topic_pairs)
            return [{"mode": "live", "scope": "discovery", "error": "subscribe_timeout", "topics": [item["topic"] for item in topics]}]
        if self._last_subscribe_error:
            self._unsubscribe_topics(topic_pairs)
            return [{"mode": "live", "scope": "discovery", "error": self._last_subscribe_error}]

        discovered = []
        seen = set()
        deadline = time.time() + timeout_seconds
        try:
            while len(discovered) < max_entities and time.time() < deadline:
                remaining = max(0.01, deadline - time.time())
                try:
                    message = self._message_queue.get(timeout=remaining)
                except Exception:
                    break
                topic = str(getattr(message, "topic", ""))
                if topic in seen:
                    continue
                parsed = self._parse_topic(topic)
                if not parsed.get("matches_sparkplug"):
                    continue
                seen.add(topic)
                discovered.append(
                    {
                        "topic": topic,
                        "sparkplug": parsed,
                        "qos": int(getattr(message, "qos", 0)),
                        "retain": bool(getattr(message, "retain", False)),
                        "sampled_at": self.now_iso(),
                    }
                )
        finally:
            self._unsubscribe_topics(topic_pairs)

        elapsed = round(time.time() - start, 3)
        return [
            {
                "mode": "live",
                "scope": "bounded_topic_sampling",
                "namespace": self._spb_config.get("namespace", self.DEFAULT_NAMESPACE),
                "discovery_message_types": list(self._spb_config.get("discovery_message_types", self.DEFAULT_DISCOVERY_MESSAGE_TYPES)),
                "include_state_topic": bool(self._spb_config.get("include_state_topic", False)),
                "state_topic_prefix": self._spb_config.get("state_topic_prefix", self.DEFAULT_STATE_TOPIC_PREFIX),
                "sample_window_seconds": timeout_seconds,
                "elapsed_seconds": elapsed,
                "max_discovered_entities": max_entities,
                "unique_topics": len(discovered),
                "topics": discovered,
                "note": "Discovery samples only Sparkplug topics observed during the bounded subscription window; it is not an authoritative broker catalog.",
            }
        ]

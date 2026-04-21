from __future__ import annotations

from typing import Any, Dict, Literal, TypedDict

ConnectorStatus = Literal["ok", "error", "partial"]
DomainType = Literal["production", "maintenance", "energy", "quality", "raw"]

COMMON_SCHEMA_EXAMPLE: Dict[str, Any] = {
    "connector": "modbus_tcp",
    "status": "ok",
    "source": {
        "host": "192.168.1.100",
        "type": "plc",
        "vendor": "schneider",
    },
    "timestamp": "2026-04-18T10:30:00Z",
    "data": {
        "domain": "production",
        "records": [],
        "metadata": {},
    },
    "elapsed_seconds": 0.8,
    "error": None,
}

REQUIRED_TOP_LEVEL_KEYS = [
    "connector",
    "status",
    "source",
    "timestamp",
    "data",
    "elapsed_seconds",
    "error",
]

REQUIRED_SOURCE_KEYS = ["host", "type", "vendor"]
REQUIRED_DATA_KEYS = ["domain", "records", "metadata"]


def validate_payload(payload: Dict[str, Any]) -> None:
    for key in REQUIRED_TOP_LEVEL_KEYS:
        if key not in payload:
            raise ValueError(f"Missing top-level key: {key}")
    for key in REQUIRED_SOURCE_KEYS:
        if key not in payload["source"]:
            raise ValueError(f"Missing source key: {key}")
    for key in REQUIRED_DATA_KEYS:
        if key not in payload["data"]:
            raise ValueError(f"Missing data key: {key}")
    if payload["status"] not in {"ok", "error", "partial"}:
        raise ValueError("Invalid status")
    if payload["data"]["domain"] not in {"production", "maintenance", "energy", "quality", "raw"}:
        raise ValueError("Invalid domain")
    if not isinstance(payload["data"]["records"], list):
        raise ValueError("data.records must be a list")
    if not isinstance(payload["data"]["metadata"], dict):
        raise ValueError("data.metadata must be a dict")

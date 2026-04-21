from __future__ import annotations

import json
import time
from typing import Any, Dict

SENSITIVE_KEYS = {'password', 'token', 'api_key', 'client_secret', 'access_token', 'refresh_token', 'aws_secret_access_key', 'aws_session_token'}


def _redact(value: Any):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            out[k] = '***' if k in SENSITIVE_KEYS and v else _redact(v)
        return out
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def log_event(level: str, event: str, **context: Dict[str, Any]) -> None:
    payload = {
        'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'level': level,
        'event': event,
        'context': _redact(context),
    }
    print(json.dumps(payload, ensure_ascii=False))

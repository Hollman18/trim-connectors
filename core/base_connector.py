from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from core.auth_manager import AuthManager
from core.errors import ConfigError
from core.retry import RetryPolicy, run_with_retry


class BaseConnector(ABC):
    connector_id: str = 'base'
    auth_type: str = 'credentials'
    category: str = 'generic'
    timeout_seconds: int = 10
    max_retries: int = 3

    def __init__(self) -> None:
        self.connected = False
        self.client: Any = None
        self._last_source: Dict[str, Any] = {}
        self.retry_policy = RetryPolicy(max_retries=self.max_retries, total_time_budget_seconds=float(self.timeout_seconds))

    @abstractmethod
    def connect(self, config: dict) -> bool:
        ...

    @abstractmethod
    def read(self, query: dict) -> dict:
        ...

    @abstractmethod
    def test(self) -> dict:
        ...

    @abstractmethod
    def discover(self) -> list:
        ...

    def disconnect(self) -> None:
        self.connected = False
        self.client = None

    def now_iso(self) -> str:
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())

    def source(self, host: Optional[str] = None, source_type: str = 'unknown', vendor: str = 'unknown', extra: Optional[dict] = None) -> Dict[str, Any]:
        payload = {
            'host': host or self._last_source.get('host') or 'unknown',
            'type': source_type,
            'vendor': vendor,
        }
        if extra:
            payload.update(extra)
        self._last_source = payload
        return payload

    def emit(self, data: dict) -> None:
        print(json.dumps(data, ensure_ascii=False))

    def ok(self, source: dict, domain: str, records: List[dict], metadata: Optional[dict] = None, elapsed_seconds: float = 0.0) -> dict:
        return {
            'connector': self.connector_id,
            'status': 'ok',
            'source': source,
            'timestamp': self.now_iso(),
            'data': {
                'domain': domain,
                'records': records,
                'metadata': metadata or {},
            },
            'elapsed_seconds': round(float(elapsed_seconds), 3),
            'error': None,
        }

    def partial(self, source: dict, domain: str, records: List[dict], metadata: Optional[dict] = None, elapsed_seconds: float = 0.0, error: Optional[dict] = None) -> dict:
        return {
            'connector': self.connector_id,
            'status': 'partial',
            'source': source,
            'timestamp': self.now_iso(),
            'data': {
                'domain': domain,
                'records': records,
                'metadata': metadata or {},
            },
            'elapsed_seconds': round(float(elapsed_seconds), 3),
            'error': error,
        }

    def fail(self, source: Optional[dict] = None, message: str = 'connection_error', elapsed_seconds: float = 0.0, code: str = 'connection_error', details: Optional[dict] = None) -> dict:
        return {
            'connector': self.connector_id,
            'status': 'error',
            'source': source or self._last_source or self.source(),
            'timestamp': self.now_iso(),
            'data': {
                'domain': 'raw',
                'records': [],
                'metadata': {},
            },
            'elapsed_seconds': round(float(elapsed_seconds), 3),
            'error': {
                'code': code,
                'message': message,
                'details': details or {},
            },
        }

    def resolve_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        resolved = AuthManager.resolve_config(config)
        AuthManager.validate_minimum_fields(self.auth_type, resolved)
        return resolved

    def require(self, config: Dict[str, Any], keys: List[str]) -> None:
        missing = [k for k in keys if config.get(k) in (None, '')]
        if missing:
            raise ConfigError(f"Missing required config keys: {', '.join(missing)}")

    def with_retry(self, fn: Callable[[], Any]):
        return run_with_retry(fn, policy=self.retry_policy)

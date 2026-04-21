from __future__ import annotations

import time
from typing import Any, Callable, Optional

from core.errors import ConnectorError


class RetryPolicy:
    def __init__(self, max_retries: int = 3, base_delay_seconds: float = 0.5, backoff_multiplier: float = 2.0, max_delay_seconds: float = 4.0, total_time_budget_seconds: float = 10.0):
        self.max_retries = max_retries
        self.base_delay_seconds = base_delay_seconds
        self.backoff_multiplier = backoff_multiplier
        self.max_delay_seconds = max_delay_seconds
        self.total_time_budget_seconds = total_time_budget_seconds

    def compute_delay(self, attempt: int) -> float:
        delay = self.base_delay_seconds * (self.backoff_multiplier ** max(0, attempt - 1))
        return min(delay, self.max_delay_seconds)


TRANSIENT_ERROR_NAMES = {
    'timeout',
    'connectionreseterror',
    'temporarilyunavailable',
    'connectionabortederror',
    'connectionrefusederror',
}


def is_transient_exception(exc: Exception) -> bool:
    if isinstance(exc, ConnectorError):
        return bool(getattr(exc, 'transient', False))
    name = exc.__class__.__name__.replace('_', '').lower()
    message = str(exc).lower()
    if name in TRANSIENT_ERROR_NAMES:
        return True
    transient_markers = [
        'timed out', 'timeout', 'temporary', 'temporarily unavailable', 'connection reset',
        'socket reset', 'broken pipe', 'connection aborted', 'try again', 'too many requests', 'rate limit',
        'service unavailable', '502', '503', '504'
    ]
    return any(marker in message for marker in transient_markers)


def run_with_retry(fn: Callable[[], Any], *, policy: Optional[RetryPolicy] = None, retry_if: Callable[[Exception], bool] = is_transient_exception):
    policy = policy or RetryPolicy()
    attempts = 0
    start = time.time()
    last_exc: Optional[Exception] = None
    while attempts <= policy.max_retries:
        attempts += 1
        try:
            return fn(), {
                'attempts': attempts,
                'retried': attempts > 1,
                'elapsed_seconds': round(time.time() - start, 3),
            }
        except Exception as exc:
            last_exc = exc
            elapsed = time.time() - start
            if attempts > policy.max_retries or not retry_if(exc) or elapsed >= policy.total_time_budget_seconds:
                raise
            time.sleep(policy.compute_delay(attempts))
    if last_exc:
        raise last_exc
    raise RuntimeError('retry_failed_without_exception')

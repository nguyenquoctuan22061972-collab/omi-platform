"""AFFOS-VRE-001 — Token-bucket rate limit + bounded retry. VRE-local (D-1), stdlib only, no network.

Clean-room re-implementation of the proven pattern: the Kalodata module is not on this branch base, so
its limiter cannot be imported without pulling in unpushed work. Same semantics, VRE-scoped.
"""
from __future__ import annotations

import time
from typing import Callable

from .config import RateLimitConfig
from .errors import RenderError


class TokenBucket:
    """Simple monotonic token bucket. `allow()` consumes a token if available."""

    def __init__(self, rate_per_second: float, burst: int, clock: Callable[[], float] = time.monotonic):
        self.rate = max(0.0001, float(rate_per_second))
        self.capacity = max(1, int(burst))
        self._tokens = float(self.capacity)
        self._clock = clock
        self._last = clock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)

    def allow(self) -> bool:
        self._refill()
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return True
        return False

    def wait_time(self) -> float:
        self._refill()
        if self._tokens >= 1.0:
            return 0.0
        return (1.0 - self._tokens) / self.rate


def _backoff(attempt: int, cfg: RateLimitConfig) -> float:
    return min(cfg.backoff_max_seconds, cfg.backoff_base_seconds * (2 ** max(0, attempt - 1)))


def run_with_retry(fn: Callable[[], object], cfg: RateLimitConfig,
                   sleeper: Callable[[float], None] = time.sleep) -> object:
    """Call fn() with bounded retries. Only RenderError.retryable failures are retried; others re-raise.

    Attempts are bounded by cfg.max_retries. Retry waits use exponential backoff. The caller's fn is
    responsible for its own cancellation/timeout (see worker.BoundedWorkerPool) — this never overlaps
    attempts.
    """
    last: BaseException | None = None
    attempts = max(1, cfg.max_retries)
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except RenderError as e:
            last = e
            if not e.retryable or attempt == attempts:
                raise
            sleeper(_backoff(attempt, cfg))
    if last is not None:
        raise last
    raise RenderError("run_with_retry exhausted with no result")

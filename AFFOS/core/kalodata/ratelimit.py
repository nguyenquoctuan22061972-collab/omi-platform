"""AFF-KD-001 — Rate limiting + bounded retry/backoff (Phase 1). Pure, deterministic, no network.

A monotonic-clock token bucket and a retry policy the live client uses. Both take an injectable clock
and sleeper so they are fully testable offline (no real waiting).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from .config import RateLimitConfig
from .errors import KalodataError


@dataclass
class TokenBucket:
    """Classic token bucket. `allow()` returns True if a token was available (and consumes it)."""
    rate_per_second: float
    burst: int
    _tokens: float = 0.0
    _last: float = 0.0
    clock: Callable[[], float] = time.monotonic

    def __post_init__(self) -> None:
        self._tokens = float(self.burst)
        self._last = self.clock()

    def _refill(self) -> None:
        now = self.clock()
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(float(self.burst), self._tokens + elapsed * self.rate_per_second)

    def allow(self) -> bool:
        self._refill()
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return True
        return False

    def wait_time(self) -> float:
        """Seconds until the next token is available (0 if one is ready now)."""
        self._refill()
        if self._tokens >= 1.0:
            return 0.0
        return (1.0 - self._tokens) / self.rate_per_second if self.rate_per_second > 0 else float("inf")


def backoff_delay(attempt: int, cfg: RateLimitConfig) -> float:
    """Exponential backoff, capped. attempt is 1-based."""
    delay = cfg.backoff_base_seconds * (2 ** max(0, attempt - 1))
    return min(delay, cfg.backoff_max_seconds)


def run_with_retry(fn: Callable[[], object], cfg: RateLimitConfig,
                   sleeper: Callable[[float], None] = time.sleep):
    """Call `fn` with bounded retries. Retries ONLY errors marked retryable; re-raises others.

    Returns fn()'s result on success. Raises the last error after cfg.max_retries attempts.
    `sleeper` is injectable so tests never actually wait.
    """
    attempt = 0
    last: Optional[BaseException] = None
    while attempt < max(1, cfg.max_retries):
        attempt += 1
        try:
            return fn()
        except KalodataError as e:
            last = e
            if not e.retryable or attempt >= cfg.max_retries:
                raise
            sleeper(backoff_delay(attempt, cfg))
    if last is not None:
        raise last
    raise RuntimeError("run_with_retry: no attempt was made")

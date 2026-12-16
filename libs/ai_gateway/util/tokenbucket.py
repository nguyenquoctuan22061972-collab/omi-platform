"""AFFOS AI Gateway — Gateway-local token bucket (AIG-P1).

R1.1 §R5 decision (CTO/CEO): the Gateway must NOT extract, move, or import Kalodata's TokenBucket. This is
an INDEPENDENT implementation authored within the Gateway. It intentionally does not import anything from
AFFOS/core/kalodata. Pure, deterministic, injectable clock → fully testable offline with no real waiting.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable


@dataclass
class TokenBucket:
    """Classic token bucket. `allow()` returns True iff a token was available (and consumes it)."""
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


def backoff_delay(attempt: int, base_seconds: float = 0.5, max_seconds: float = 8.0) -> float:
    """Exponential backoff, capped. `attempt` is 1-based."""
    delay = base_seconds * (2 ** max(0, attempt - 1))
    return min(delay, max_seconds)

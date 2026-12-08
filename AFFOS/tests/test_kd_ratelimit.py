"""QA — AFF-KD-001 rate limiting + bounded retry/backoff (Phase 1). Deterministic, no real waiting."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import ratelimit                               # noqa: E402
from kalodata.config import RateLimitConfig                  # noqa: E402
from kalodata.errors import RateLimitError, AuthError        # noqa: E402


class FakeClock:
    def __init__(self):
        self.t = 0.0
    def __call__(self):
        return self.t
    def advance(self, dt):
        self.t += dt


class TestTokenBucket(unittest.TestCase):
    def test_burst_then_refill(self):
        clk = FakeClock()
        b = ratelimit.TokenBucket(rate_per_second=2.0, burst=2, clock=clk)
        self.assertTrue(b.allow())
        self.assertTrue(b.allow())
        self.assertFalse(b.allow())              # burst exhausted
        clk.advance(0.5)                          # 0.5s * 2/s = 1 token
        self.assertTrue(b.allow())
        self.assertFalse(b.allow())

    def test_wait_time(self):
        clk = FakeClock()
        b = ratelimit.TokenBucket(rate_per_second=1.0, burst=1, clock=clk)
        self.assertTrue(b.allow())
        self.assertGreater(b.wait_time(), 0.0)


class TestRetry(unittest.TestCase):
    def test_retries_retryable_then_succeeds(self):
        cfg = RateLimitConfig(max_retries=3)
        slept = []
        calls = {"n": 0}
        def fn():
            calls["n"] += 1
            if calls["n"] < 2:
                raise RateLimitError("429")
            return "ok"
        out = ratelimit.run_with_retry(fn, cfg, sleeper=slept.append)
        self.assertEqual(out, "ok")
        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(slept), 1)          # one backoff before the successful retry

    def test_non_retryable_raises_immediately(self):
        cfg = RateLimitConfig(max_retries=3)
        slept = []
        def fn():
            raise AuthError("403")
        with self.assertRaises(AuthError):
            ratelimit.run_with_retry(fn, cfg, sleeper=slept.append)
        self.assertEqual(slept, [])              # never retried

    def test_bounded_attempts(self):
        cfg = RateLimitConfig(max_retries=3)
        slept = []
        calls = {"n": 0}
        def fn():
            calls["n"] += 1
            raise RateLimitError("429")
        with self.assertRaises(RateLimitError):
            ratelimit.run_with_retry(fn, cfg, sleeper=slept.append)
        self.assertEqual(calls["n"], 3)          # exactly max_retries attempts

    def test_backoff_is_capped(self):
        cfg = RateLimitConfig(backoff_base_seconds=1.0, backoff_max_seconds=4.0)
        self.assertEqual(ratelimit.backoff_delay(1, cfg), 1.0)
        self.assertEqual(ratelimit.backoff_delay(2, cfg), 2.0)
        self.assertEqual(ratelimit.backoff_delay(3, cfg), 4.0)
        self.assertEqual(ratelimit.backoff_delay(9, cfg), 4.0)   # capped


if __name__ == "__main__":
    unittest.main()

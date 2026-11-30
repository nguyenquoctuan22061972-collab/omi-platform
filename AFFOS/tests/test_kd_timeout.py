"""QA — AFF-KD-001 transport timeout enforcement (KD-REV-03). Deterministic; no real network."""
import os
import sys
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                         # noqa: E402
from kalodata.client import LiveKalodataClient, RawHttpResponse, call_with_timeout  # noqa: E402
from kalodata.config import load_config, EndpointSpec, RateLimitConfig  # noqa: E402
from kalodata.errors import TimeoutError_                              # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "k",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="rows")}


def _cfg(timeout=0.05, retries=2):
    cfg = load_config(env=READY_ENV, endpoints=SPEC)
    # replace rate_limit with a short timeout + bounded retries (frozen dataclass -> rebuild)
    from dataclasses import replace
    return replace(cfg, rate_limit=RateLimitConfig(timeout_seconds=timeout, max_retries=retries,
                                                   backoff_base_seconds=0.0, backoff_max_seconds=0.0))


class TestCallWithTimeout(unittest.TestCase):
    def test_returns_fast_value(self):
        self.assertEqual(call_with_timeout(lambda: 42, 1.0), 42)

    def test_blocking_fn_times_out_within_bound(self):
        ev = threading.Event()  # never set -> fn blocks forever
        start = time.monotonic()
        with self.assertRaises(TimeoutError_):
            call_with_timeout(lambda: ev.wait(), 0.05)
        self.assertLess(time.monotonic() - start, 1.0)   # returned control well within a second

    def test_propagates_fn_error(self):
        def boom():
            raise ValueError("x")
        with self.assertRaises(ValueError):
            call_with_timeout(boom, 1.0)


class TestClientTimeout(unittest.TestCase):
    def test_timeout_reaches_transport_boundary(self):
        seen = {}
        def transport(req):
            seen["timeout"] = req.timeout_seconds
            return RawHttpResponse(200, {"rows": []})
        c = LiveKalodataClient(_cfg(timeout=7.5), transport=transport, env=READY_ENV,
                               sleeper=lambda s: None)
        c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(seen["timeout"], 7.5)           # configured timeout carried to the transport

    def test_hung_transport_raises_timeout_bounded_retries(self):
        ev = threading.Event()
        calls = {"n": 0}
        def transport(req):
            calls["n"] += 1
            ev.wait()                                    # hang
            return RawHttpResponse(200, {"rows": []})
        c = LiveKalodataClient(_cfg(timeout=0.05, retries=2), transport=transport, env=READY_ENV,
                               sleeper=lambda s: None)
        with self.assertRaises(TimeoutError_):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(calls["n"], 2)                  # retries bounded (max_retries attempts)

    def test_injected_timeout_runner_is_used(self):
        # Deterministic wiring proof without real threads: a runner that always times out.
        def always_timeout(fn, timeout):
            raise TimeoutError_(f"forced timeout {timeout}")
        calls = {"n": 0}
        def transport(req):
            calls["n"] += 1
            return RawHttpResponse(200, {"rows": []})
        c = LiveKalodataClient(_cfg(timeout=5.0, retries=3), transport=transport, env=READY_ENV,
                               sleeper=lambda s: None, timeout_runner=always_timeout)
        with self.assertRaises(TimeoutError_):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(calls["n"], 0)                  # transport never actually ran


if __name__ == "__main__":
    unittest.main()

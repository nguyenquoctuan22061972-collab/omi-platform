"""QA — AFF-KD-001 timeout + cancellation (KD-R2-03). Real threads, short timeouts; no network."""
import os
import sys
import threading
import time
import unittest
from dataclasses import replace

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                               # noqa: E402
from kalodata.client import (LiveKalodataClient, RawHttpResponse,            # noqa: E402
                             CancellableHttpTransport, call_with_timeout)
from kalodata.config import load_config, EndpointSpec, RateLimitConfig       # noqa: E402
from kalodata.errors import TimeoutError_, TransportCancellationError, ConfigError  # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "k",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="rows")}


def _cfg(timeout=0.05, retries=2):
    cfg = load_config(env=READY_ENV, endpoints=SPEC)
    return replace(cfg, rate_limit=RateLimitConfig(timeout_seconds=timeout, max_retries=retries,
                                                   backoff_base_seconds=0.0, backoff_max_seconds=0.0))


def _client(transport, *, timeout=0.05, retries=2, grace=0.1):
    return LiveKalodataClient(_cfg(timeout, retries), transport=transport, env=READY_ENV,
                              sleeper=lambda s: None, cancel_grace_seconds=grace)


class TestCallWithTimeout(unittest.TestCase):
    def test_returns_fast_value(self):
        self.assertEqual(call_with_timeout(lambda: 42, 1.0), 42)

    def test_blocking_times_out(self):
        ev = threading.Event()
        with self.assertRaises(TimeoutError_):
            call_with_timeout(lambda: ev.wait(), 0.05)

    def test_propagates_error(self):
        def boom():
            raise ValueError("x")
        with self.assertRaises(ValueError):
            call_with_timeout(boom, 1.0)


class TestTransportCancellation(unittest.TestCase):
    def test_timeout_reaches_transport_boundary(self):
        seen = {}
        def t(req, cancel):
            seen["timeout"] = req.timeout_seconds
            return RawHttpResponse(200, {"rows": []})
        _client(CancellableHttpTransport(t), timeout=7.5).fetch(
            contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(seen["timeout"], 7.5)

    def test_refuses_non_cancellable_transport(self):
        c = _client(lambda req, cancel: RawHttpResponse(200, {"rows": []}))   # not wrapped => no flag
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))

    def test_cooperative_cancel_no_overlap_bounded_retries(self):
        st = {"calls": 0, "concurrent": 0, "max": 0}
        lock = threading.Lock()
        def t(req, cancel):
            with lock:
                st["calls"] += 1
                st["concurrent"] += 1
                st["max"] = max(st["max"], st["concurrent"])
            try:
                cancel.wait(req.timeout_seconds + 5)      # cooperative: unblocks on cancel
                return RawHttpResponse(200, {"rows": []})
            finally:
                with lock:
                    st["concurrent"] -= 1
        c = _client(CancellableHttpTransport(t), timeout=0.05, retries=2, grace=1.0)
        with self.assertRaises(TimeoutError_):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(st["calls"], 2)                  # bounded retries
        self.assertEqual(st["max"], 1)                    # never two requests in flight at once

    def test_uncancellable_transport_not_retried(self):
        st = {"calls": 0}
        def t(req, cancel):                               # ignores cancel -> cannot be cancelled
            st["calls"] += 1
            time.sleep(0.5)
            return RawHttpResponse(200, {"rows": []})
        c = _client(CancellableHttpTransport(t), timeout=0.05, retries=3, grace=0.05)
        with self.assertRaises(TransportCancellationError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(st["calls"], 1)                  # no retry started alongside a running request


if __name__ == "__main__":
    unittest.main()

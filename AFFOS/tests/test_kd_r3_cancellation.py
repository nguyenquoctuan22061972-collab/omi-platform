"""QA — AFF-KD-001 R3-03: timeout + cancellation safety is PROVEN, not assumed.

Proves: (a) cancellation actually reaches the transport, (b) the previous attempt has stopped before a
retry starts, (c) no two transport attempts ever overlap, and (d) an uncancellable transport cannot
silently spawn unbounded background work (it is refused and NOT retried). No real network.
"""
import dataclasses
import os
import sys
import threading
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                              # noqa: E402
from kalodata.config import load_config, EndpointSpec, RateLimitConfig      # noqa: E402
from kalodata.client import (LiveKalodataClient, RawHttpResponse,           # noqa: E402
                             CancellableHttpTransport)
from kalodata.metering import KalodataMeter                                 # noqa: E402
from kalodata.errors import TimeoutError_, TransportCancellationError       # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "secretval",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="data.rows")}
OK_BODY = {"data": {"rows": []}}


def _client(tx, *, max_retries=3, timeout=0.05, grace=0.3, budget=1.0):
    env = dict(READY_ENV)
    cfg = dataclasses.replace(load_config(env=env, endpoints=SPEC),
                              rate_limit=RateLimitConfig(timeout_seconds=timeout, max_retries=max_retries))
    m = KalodataMeter(None, budget_usd=budget)
    c = LiveKalodataClient(cfg, transport=CancellableHttpTransport(tx), env=env, meter=m,
                           sleeper=lambda _s: None, cancel_grace_seconds=grace)
    return c, m


def _q():
    return contracts.Query(capability=contracts.PRODUCT_RANKING)


class TestCancellationSafety(unittest.TestCase):
    def test_cancellation_reaches_the_transport(self):
        observed = {"cancelled": False}
        def tx(req, cancel):
            if cancel.wait(2.0):                       # blocks until the client sets the cancel Event
                observed["cancelled"] = True
            return RawHttpResponse(status=200, body=OK_BODY)
        c, _ = _client(tx, max_retries=1, timeout=0.05, grace=0.5)
        with self.assertRaises(TimeoutError_):         # timed out, cancelled, worker joined → retryable
            c.fetch(_q())
        self.assertTrue(observed["cancelled"])         # the cancel signal truly reached the transport

    def test_no_overlapping_attempts_across_retries(self):
        inflight = {"cur": 0, "max": 0}
        state = {"i": 0}
        lock = threading.Lock()
        def tx(req, cancel):
            with lock:
                inflight["cur"] += 1
                inflight["max"] = max(inflight["max"], inflight["cur"])
            try:
                with lock:
                    state["i"] += 1
                    attempt = state["i"]
                if attempt < 3:
                    cancel.wait(2.0)                   # cancelled on timeout → this attempt ends
                    return RawHttpResponse(status=200, body=OK_BODY)
                return RawHttpResponse(status=200, body={"data": {"rows": [{"id": "x"}]}})
            finally:
                with lock:
                    inflight["cur"] -= 1
        c, _ = _client(tx, max_retries=3, timeout=0.05, grace=0.5)
        r = c.fetch(_q())                              # attempts 1,2 time out (join first), attempt 3 succeeds
        self.assertFalse(r.is_mock)
        self.assertEqual(state["i"], 3)
        self.assertEqual(inflight["max"], 1)           # never two transport calls running at once

    def test_previous_attempt_stopped_before_retry(self):
        """A retry (TimeoutError_) is only raised AFTER the worker has joined — so no retry starts while a
        previous attempt may still be running."""
        running = {"peak": 0, "cur": 0}
        lock = threading.Lock()
        done_events = []
        def tx(req, cancel):
            ev = threading.Event()
            with lock:
                running["cur"] += 1
                running["peak"] = max(running["peak"], running["cur"])
                done_events.append(ev)
            cancel.wait(2.0)
            with lock:
                running["cur"] -= 1
            ev.set()
            return RawHttpResponse(status=200, body=OK_BODY)
        c, _ = _client(tx, max_retries=2, timeout=0.05, grace=0.5)
        with self.assertRaises(TimeoutError_):
            c.fetch(_q())
        # every started worker had finished (running back to 0) and peak concurrency was 1
        self.assertEqual(running["cur"], 0)
        self.assertEqual(running["peak"], 1)

    def test_uncancellable_transport_refused_not_retried(self):
        """A transport that ignores cancellation is refused (non-retryable) and NOT retried — a timeout
        cannot silently create unbounded background work."""
        started = {"n": 0}
        release = threading.Event()
        def tx(req, cancel):                           # ignores `cancel` entirely
            with threading.Lock():
                started["n"] += 1
            release.wait(1.0)                          # bounded; ends on its own regardless of cancel
            return RawHttpResponse(status=200, body=OK_BODY)
        c, m = _client(tx, max_retries=3, timeout=0.05, grace=0.1)
        try:
            with self.assertRaises(TransportCancellationError):
                c.fetch(_q())
            self.assertEqual(started["n"], 1)          # exactly one attempt; no overlapping retry started
        finally:
            release.set()                              # let the single bounded worker finish


if __name__ == "__main__":
    unittest.main()

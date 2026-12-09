"""QA — AFF-KD-001 R4-03: non-cooperative transport workers are CONTAINED by an explicit bounded policy.

Python cannot forcibly terminate a thread that ignores cancellation. These tests prove the client:
  (a) records a worker that is still alive after the cancel grace as a leaked (non-cooperative) worker,
  (b) fails CLOSED with a typed WorkerContainmentError once the bound is reached — before reserving cost,
  (c) releases a slot ONLY when the stuck worker actually exits (not on a timer),
  (d) does not retry a non-cooperative attempt, and never miscounts a worker that cancels cleanly.
No real network — a fake transport that ignores the cancel Event stands in for a broken provider client.
Every stuck worker is bounded (<=1s) and released in a finally, so the suite never hangs.
"""
import dataclasses
import os
import sys
import threading
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                              # noqa: E402
from kalodata.config import load_config, EndpointSpec, RateLimitConfig      # noqa: E402
from kalodata.client import (LiveKalodataClient, RawHttpResponse,           # noqa: E402
                             CancellableHttpTransport)
from kalodata.metering import KalodataMeter                                 # noqa: E402
from kalodata.errors import (TimeoutError_, TransportCancellationError,     # noqa: E402
                             WorkerContainmentError)

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "secretval",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="data.rows")}
OK_BODY = {"data": {"rows": [{"id": "x"}]}}


def _client(tx, *, max_retries=1, timeout=0.05, grace=0.05, budget=1.0, meter=None, max_noncoop=2):
    env = dict(READY_ENV)
    cfg = dataclasses.replace(load_config(env=env, endpoints=SPEC),
                              rate_limit=RateLimitConfig(timeout_seconds=timeout, max_retries=max_retries))
    m = meter or KalodataMeter(None, budget_usd=budget)
    c = LiveKalodataClient(cfg, transport=CancellableHttpTransport(tx), env=env, meter=m,
                           sleeper=lambda _s: None, cancel_grace_seconds=grace,
                           max_noncooperative_workers=max_noncoop)
    return c, m


def _q():
    return contracts.Query(capability=contracts.PRODUCT_RANKING)


def _wait_until(pred, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def _noncoop_transport(release):
    """A transport that IGNORES the cancel Event — it only returns when `release` is set (bounded 1s)."""
    def tx(req, cancel):
        release.wait(1.0)                                 # never checks `cancel`; bounded so tests can't hang
        return RawHttpResponse(status=200, body=OK_BODY)
    return tx


class TestWorkerContainment(unittest.TestCase):
    def test_noncooperative_worker_is_counted(self):
        release = threading.Event()
        c, _ = _client(_noncoop_transport(release), max_noncoop=2)
        try:
            with self.assertRaises(TransportCancellationError):
                c.fetch(_q())
            self.assertEqual(c._noncooperative_count(), 1)         # the stuck worker is tracked
        finally:
            release.set()

    def test_fail_closed_at_bound(self):
        release = threading.Event()
        c, _ = _client(_noncoop_transport(release), max_noncoop=1)
        try:
            with self.assertRaises(TransportCancellationError):    # 1st leak fills the only slot
                c.fetch(_q())
            self.assertEqual(c._noncooperative_count(), 1)
            with self.assertRaises(WorkerContainmentError):        # 2nd attempt fails CLOSED
                c.fetch(_q())
        finally:
            release.set()

    def test_containment_error_is_not_retryable(self):
        self.assertFalse(WorkerContainmentError().retryable)

    def test_containment_gate_reserves_nothing(self):
        """When the gate trips, no reservation is taken for the refused attempt — budget is untouched."""
        release = threading.Event()
        shared = KalodataMeter(None, budget_usd=1.0)
        c, _ = _client(_noncoop_transport(release), max_noncoop=1, meter=shared)
        try:
            with self.assertRaises(TransportCancellationError):
                c.fetch(_q())
            spent_after_leak = shared.spent_estimate               # the leaked attempt was settled (0.01)
            self.assertAlmostEqual(spent_after_leak, 0.01, places=6)
            with self.assertRaises(WorkerContainmentError):
                c.fetch(_q())
            self.assertAlmostEqual(shared.spent_estimate, spent_after_leak, places=6)  # no new charge
            self.assertEqual(shared.reserved_estimate, 0.0)        # no dangling reservation
        finally:
            release.set()

    def test_slot_released_only_when_worker_exits(self):
        """The slot is freed when — and only when — the stuck worker actually exits; then live calls resume."""
        release = threading.Event()
        c, _ = _client(_noncoop_transport(release), max_noncoop=1)
        with self.assertRaises(TransportCancellationError):
            c.fetch(_q())
        self.assertEqual(c._noncooperative_count(), 1)             # still held while worker is stuck
        release.set()                                              # the worker can now exit
        self.assertTrue(_wait_until(lambda: c._noncooperative_count() == 0))  # slot freed on real exit
        # a fresh cooperative call is allowed again now that the slot is free
        c.transport = CancellableHttpTransport(lambda req, cancel: RawHttpResponse(status=200, body=OK_BODY))
        r = c.fetch(_q())
        self.assertFalse(r.is_mock)

    def test_noncooperative_attempt_is_not_retried(self):
        """A non-cooperative worker triggers exactly one attempt — no overlapping retry is ever started."""
        release = threading.Event()
        started = {"n": 0}
        lock = threading.Lock()
        def tx(req, cancel):
            with lock:
                started["n"] += 1
            release.wait(1.0)
            return RawHttpResponse(status=200, body=OK_BODY)
        c, _ = _client(tx, max_retries=3, max_noncoop=5)
        try:
            with self.assertRaises(TransportCancellationError):
                c.fetch(_q())
            self.assertEqual(started["n"], 1)                      # exactly one attempt
        finally:
            release.set()

    def test_clean_cancellation_does_not_count_as_leaked(self):
        """A transport that honors cancellation (returns within grace) is NOT counted as non-cooperative."""
        def tx(req, cancel):
            cancel.wait(2.0)                                       # returns promptly once cancelled
            return RawHttpResponse(status=200, body=OK_BODY)
        c, _ = _client(tx, max_retries=1, timeout=0.05, grace=0.5)
        with self.assertRaises(TimeoutError_):                     # timed out, cancelled cleanly, joined
            c.fetch(_q())
        self.assertEqual(c._noncooperative_count(), 0)            # nothing leaked
        # since no slot is held, a subsequent clean call is allowed
        c.transport = CancellableHttpTransport(lambda req, cancel: RawHttpResponse(status=200, body=OK_BODY))
        self.assertFalse(c.fetch(_q()).is_mock)

    def test_containment_is_per_client_instance(self):
        """Containment state is per-client: one client failing closed does not block an independent client."""
        release = threading.Event()
        shared = KalodataMeter(None, budget_usd=10.0)
        a, _ = _client(_noncoop_transport(release), max_noncoop=1, meter=shared)
        b, _ = _client(lambda req, cancel: RawHttpResponse(status=200, body=OK_BODY),
                       max_noncoop=1, meter=shared)
        try:
            with self.assertRaises(TransportCancellationError):
                a.fetch(_q())
            with self.assertRaises(WorkerContainmentError):        # client A is now fail-closed
                a.fetch(_q())
            self.assertFalse(b.fetch(_q()).is_mock)                # client B is unaffected
        finally:
            release.set()


if __name__ == "__main__":
    unittest.main()

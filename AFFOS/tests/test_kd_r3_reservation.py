"""QA — AFF-KD-001 R3-02: cost reservation is correct ACROSS RETRIES.

Every potentially-billable transport attempt gets its own reservation; failed/uncertain attempts are
settled conservatively; and the budget caps the number of paid attempts (one reservation is never reused
for several paid attempts). No real network — a fake cancellable transport drives the paths offline.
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
from kalodata.errors import BudgetError, TimeoutError_                      # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "secretval",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="data.rows")}
OK_BODY = {"data": {"rows": [{"id": "x"}]}}


def ct(fn):
    return CancellableHttpTransport(fn)


def _client(tx, *, budget=1.0, cpr="0.01", max_retries=3, timeout=15.0, grace=0.3, meter=None):
    env = dict(READY_ENV)
    env["KALODATA_BUDGET_USD"] = str(budget)
    env["KALODATA_COST_PER_REQUEST_USD"] = cpr
    cfg = dataclasses.replace(load_config(env=env, endpoints=SPEC),
                              rate_limit=RateLimitConfig(timeout_seconds=timeout, max_retries=max_retries))
    m = meter or KalodataMeter(None, budget_usd=budget)
    c = LiveKalodataClient(cfg, transport=ct(tx), env=env, meter=m,
                           sleeper=lambda _s: None, cancel_grace_seconds=grace)
    return c, m


def _q():
    return contracts.Query(capability=contracts.PRODUCT_RANKING)


class TestPerAttemptReservation(unittest.TestCase):
    def test_each_retry_reserves_and_settles(self):
        """transient, transient, success → 3 billable attempts → spent = 3×est, reservations reconciled."""
        calls = {"n": 0}
        def tx(req, cancel):
            calls["n"] += 1
            if calls["n"] < 3:
                return RawHttpResponse(status=500)          # TransientError (retryable)
            return RawHttpResponse(status=200, body=OK_BODY)
        c, m = _client(tx, budget=1.0, max_retries=3)
        r = c.fetch(_q())
        self.assertEqual(calls["n"], 3)
        self.assertFalse(r.is_mock)
        self.assertAlmostEqual(m.spent_estimate, 0.03, places=6)   # 2 settled-uncertain + 1 committed
        self.assertEqual(m.reserved_estimate, 0.0)                 # consistency: nothing left reserved

    def test_budget_bounds_number_of_paid_attempts(self):
        """All attempts fail transiently; budget funds only 2 → stops at BudgetError, never over budget."""
        def tx(req, cancel):
            return RawHttpResponse(status=500)
        c, m = _client(tx, budget=0.02, max_retries=5)              # budget funds exactly 2 reservations
        with self.assertRaises(BudgetError):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.02, places=6)   # exactly 2 paid attempts
        self.assertLessEqual(m.spent_estimate, 0.02 + 1e-9)        # never exceeds the ceiling
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_timeout_with_uncertain_billing_is_counted(self):
        """A timed-out attempt may have been billed → settle_uncertain counts it (never under-counts)."""
        def tx(req, cancel):
            cancel.wait(2.0)                                        # returns promptly once cancelled
            return RawHttpResponse(status=200, body=OK_BODY)
        c, m = _client(tx, budget=1.0, max_retries=1, timeout=0.05, grace=0.5)
        with self.assertRaises(TimeoutError_):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)   # uncertain → billed conservatively
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_success_reservation_consistency(self):
        def tx(req, cancel):
            return RawHttpResponse(status=200, body=OK_BODY)
        c, m = _client(tx, budget=1.0)
        c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_concurrent_requests_cannot_bypass_budget(self):
        """Two concurrent fetches sharing a 1-call budget: exactly one is billed, the other is refused."""
        def tx(req, cancel):
            return RawHttpResponse(status=200, body=OK_BODY)
        shared = KalodataMeter(None, budget_usd=0.01)              # funds exactly ONE paid call
        results = {"ok": 0, "budget": 0, "other": 0}
        rlock = threading.Lock()
        barrier = threading.Barrier(2)

        def worker():
            c, _ = _client(tx, budget=0.01, meter=shared)
            barrier.wait()
            try:
                c.fetch(_q())
                with rlock:
                    results["ok"] += 1
            except BudgetError:
                with rlock:
                    results["budget"] += 1
            except Exception:
                with rlock:
                    results["other"] += 1

        ts = [threading.Thread(target=worker) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(results["ok"], 1)                         # only one paid call got through
        self.assertEqual(results["budget"], 1)                     # the other refused by the ceiling
        self.assertEqual(results["other"], 0)
        self.assertAlmostEqual(shared.spent_estimate, 0.01, places=6)
        self.assertEqual(shared.reserved_estimate, 0.0)


if __name__ == "__main__":
    unittest.main()

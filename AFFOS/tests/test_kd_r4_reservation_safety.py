"""QA — AFF-KD-001 R4-02: the per-attempt reservation is reconciled EXACTLY ONCE on EVERY exit path.

R3 settled reservations only for KalodataError. R4-02 proves that a transport raising a *non-Kalodata*
error (OSError, RuntimeError, ValueError, TypeError, or even a bare BaseException) no longer leaks a
reservation: the attempt is settled conservatively (possibly billed), the budget is never under- or
double-counted, and only a *retryable KalodataError* is ever retried. No real network — a fake cancellable
transport drives every path offline.

Each test asserts the final budget triple: spent (committed/settled), reserved (must return to 0), and the
implied available budget (budget - spent - reserved).
"""
import dataclasses
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                              # noqa: E402
from kalodata.config import load_config, EndpointSpec, RateLimitConfig      # noqa: E402
from kalodata.client import (LiveKalodataClient, RawHttpResponse,           # noqa: E402
                             CancellableHttpTransport)
from kalodata.metering import KalodataMeter                                 # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "secretval",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="data.rows")}
OK_BODY = {"data": {"rows": [{"id": "x"}]}}


class Boom(BaseException):
    """A non-Exception BaseException, to prove reconciliation happens even for the broadest failures."""


def _client(tx, *, budget=1.0, cpr="0.01", max_retries=3, timeout=15.0, grace=0.3, meter=None):
    env = dict(READY_ENV)
    env["KALODATA_BUDGET_USD"] = str(budget)
    env["KALODATA_COST_PER_REQUEST_USD"] = cpr
    cfg = dataclasses.replace(load_config(env=env, endpoints=SPEC),
                              rate_limit=RateLimitConfig(timeout_seconds=timeout, max_retries=max_retries))
    m = meter or KalodataMeter(None, budget_usd=budget)
    c = LiveKalodataClient(cfg, transport=CancellableHttpTransport(tx), env=env, meter=m,
                           sleeper=lambda _s: None, cancel_grace_seconds=grace)
    return c, m


def _q():
    return contracts.Query(capability=contracts.PRODUCT_RANKING)


class TestReservationSafetyAllExceptions(unittest.TestCase):
    def test_oserror_settles_reservation_no_leak(self):
        """Transport raises OSError (non-Kalodata) → error propagates, reservation settled, none dangling."""
        def tx(req, cancel):
            raise OSError("socket blew up")
        c, m = _client(tx, budget=1.0, max_retries=1)
        with self.assertRaises(OSError):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)   # settled conservatively (possibly billed)
        self.assertEqual(m.reserved_estimate, 0.0)                 # NO leaked reservation

    def test_runtimeerror_settles_reservation(self):
        def tx(req, cancel):
            raise RuntimeError("provider SDK bug")
        c, m = _client(tx, budget=1.0, max_retries=1)
        with self.assertRaises(RuntimeError):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_non_kalodata_error_is_not_retried(self):
        """A non-Kalodata error is never retryable → exactly one attempt even with retries configured."""
        calls = {"n": 0}
        def tx(req, cancel):
            calls["n"] += 1
            raise OSError("boom")
        c, m = _client(tx, budget=1.0, max_retries=3)
        with self.assertRaises(OSError):
            c.fetch(_q())
        self.assertEqual(calls["n"], 1)                            # NOT retried
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)   # one reservation, settled once
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_base_exception_settles_and_reraises(self):
        """Even a bare BaseException reconciles the reservation before propagating (no leak)."""
        def tx(req, cancel):
            raise Boom("hard stop from deep in the transport")
        c, m = _client(tx, budget=1.0, max_retries=2)
        with self.assertRaises(Boom):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_typeerror_reconciled_exactly_once(self):
        def tx(req, cancel):
            raise TypeError("bad kwargs")
        c, m = _client(tx, budget=1.0, max_retries=1)
        with self.assertRaises(TypeError):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)   # exactly one settle, not double
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_success_still_commits_exactly_once(self):
        """Regression guard: broadening the except to BaseException must not double-charge a success."""
        def tx(req, cancel):
            return RawHttpResponse(status=200, body=OK_BODY)
        c, m = _client(tx, budget=1.0)
        r = c.fetch(_q())
        self.assertFalse(r.is_mock)
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)   # committed once
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_non_kalodata_error_never_exceeds_budget(self):
        """Tiny budget funds exactly one reservation; an OSError settles it and nothing exceeds the ceiling."""
        def tx(req, cancel):
            raise OSError("boom")
        c, m = _client(tx, budget=0.01, max_retries=5)             # budget funds exactly ONE reservation
        with self.assertRaises(OSError):
            c.fetch(_q())
        self.assertAlmostEqual(m.spent_estimate, 0.01, places=6)
        self.assertLessEqual(m.spent_estimate, 0.01 + 1e-9)        # never over the ceiling
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_retryable_then_non_kalodata_error_stops(self):
        """Attempt 1 is a retryable 500; attempt 2 raises OSError → stop (not retryable), both settled."""
        calls = {"n": 0}
        def tx(req, cancel):
            calls["n"] += 1
            if calls["n"] == 1:
                return RawHttpResponse(status=500)                 # TransientError (retryable)
            raise OSError("second attempt died")
        c, m = _client(tx, budget=1.0, max_retries=5)
        with self.assertRaises(OSError):
            c.fetch(_q())
        self.assertEqual(calls["n"], 2)                            # stopped after the non-Kalodata error
        self.assertAlmostEqual(m.spent_estimate, 0.02, places=6)   # 2 settled-uncertain attempts
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_available_budget_exact_after_sequential_failures(self):
        """Two sequential fetches, each dying with a non-Kalodata error, settle independently — no
        cross-call reservation leak; available budget = budget - sum(settled)."""
        def tx(req, cancel):
            raise OSError("boom")
        budget = 1.0
        shared = KalodataMeter(None, budget_usd=budget)
        c, _ = _client(tx, budget=budget, max_retries=1, meter=shared)
        for _ in range(2):
            with self.assertRaises(OSError):
                c.fetch(_q())
        self.assertAlmostEqual(shared.spent_estimate, 0.02, places=6)    # 2 settled reservations
        self.assertEqual(shared.reserved_estimate, 0.0)                  # nothing dangling
        available = budget - shared.spent_estimate - shared.reserved_estimate
        self.assertAlmostEqual(available, 0.98, places=6)                # exact remaining budget


if __name__ == "__main__":
    unittest.main()

"""QA — AFF-KD-001 cost metering + budget reservation hardening (KD-R2-02)."""
import os
import sqlite3
import sys
import threading
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

from kalodata.metering import KalodataMeter       # noqa: E402
from kalodata.errors import BudgetError, ConfigError  # noqa: E402
import cost_ledger                                 # noqa: E402

NAN = float("nan")
INF = float("inf")


def _ledger():
    conn = sqlite3.connect(":memory:")
    led = cost_ledger.CostLedger(conn)
    led.init_schema()
    return led


class TestMeterBasics(unittest.TestCase):
    def test_mock_fetch_is_zero_cost(self):
        m = KalodataMeter(_ledger(), budget_usd=0.0)
        self.assertIsNotNone(m.record_fetch("product_ranking", estimated_usd=0.0, is_mock=True))
        self.assertEqual(m.spent_estimate, 0.0)

    def test_no_ledger_is_noop(self):
        m = KalodataMeter(None, budget_usd=5.0)
        self.assertIsNone(m.record_fetch("shop_ranking", estimated_usd=0.0))

    def test_within_budget_passes(self):
        m = KalodataMeter(None, budget_usd=1.0)
        m.record_fetch("video_ranking", estimated_usd=0.2, is_mock=False)
        m.record_fetch("video_ranking", estimated_usd=0.2, is_mock=False)
        self.assertAlmostEqual(m.spent_estimate, 0.4)


class TestValidation(unittest.TestCase):
    def test_invalid_budget_rejected(self):
        for bad in (-1.0, NAN, INF, "x", None, True):
            with self.assertRaises(ConfigError):
                KalodataMeter(None, budget_usd=bad)

    def test_invalid_price_rejected_on_reserve(self):
        m = KalodataMeter(None, budget_usd=10.0)
        for bad in (-0.01, NAN, INF, True):
            with self.assertRaises(ConfigError):
                m.reserve("product_ranking", bad)

    def test_zero_price_is_free_mock(self):
        m = KalodataMeter(None, budget_usd=0.0)
        tok = m.reserve("product_ranking", 0.0, is_mock=True)
        m.commit(tok)
        self.assertEqual(m.spent_estimate, 0.0)

    def test_unfunded_paid_reserve_refused(self):
        m = KalodataMeter(None, budget_usd=0.0)
        with self.assertRaises(BudgetError):
            m.reserve("product_ranking", 0.01)


class TestReservationLifecycle(unittest.TestCase):
    def test_commit_counts_spend(self):
        m = KalodataMeter(None, budget_usd=1.0)
        tok = m.reserve("product_ranking", 0.3)
        self.assertAlmostEqual(m.reserved_estimate, 0.3)
        m.commit(tok)
        self.assertAlmostEqual(m.spent_estimate, 0.3)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_release_does_not_count(self):
        m = KalodataMeter(None, budget_usd=1.0)
        tok = m.reserve("product_ranking", 0.3)
        m.release(tok)
        self.assertEqual(m.spent_estimate, 0.0)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_settle_uncertain_counts_conservatively(self):
        m = KalodataMeter(None, budget_usd=1.0)
        tok = m.reserve("product_ranking", 0.3)
        m.settle_uncertain(tok)
        self.assertAlmostEqual(m.spent_estimate, 0.3)     # possibly-billed counted as spent

    def test_double_reconcile_is_safe(self):
        m = KalodataMeter(None, budget_usd=1.0)
        tok = m.reserve("product_ranking", 0.3)
        m.commit(tok)
        m.commit(tok)                                     # no-op second time
        m.settle_uncertain(tok)                           # no-op
        self.assertAlmostEqual(m.spent_estimate, 0.3)

    def test_reservation_blocks_further_reserve_at_ceiling(self):
        m = KalodataMeter(None, budget_usd=0.01)
        m.reserve("product_ranking", 0.01)                # outstanding reservation holds the ceiling
        with self.assertRaises(BudgetError):
            m.reserve("product_ranking", 0.01)


class TestConcurrency(unittest.TestCase):
    def test_concurrent_reserves_cannot_both_pass_ceiling(self):
        # Budget fits exactly one 0.01 reservation; two threads race -> exactly one succeeds.
        m = KalodataMeter(None, budget_usd=0.01)
        start = threading.Barrier(2)
        results = []
        rlock = threading.Lock()

        def worker():
            start.wait()
            try:
                m.reserve("product_ranking", 0.01)
                with rlock:
                    results.append("ok")
            except BudgetError:
                with rlock:
                    results.append("blocked")

        ts = [threading.Thread(target=worker) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sorted(results), ["blocked", "ok"])   # exactly one slipped under the ceiling


class TestAuditEvidence(unittest.TestCase):
    def test_reserve_and_commit_append_only_rows(self):
        led = _ledger()
        m = KalodataMeter(led, budget_usd=1.0)
        tok = m.reserve("product_ranking", 0.2, is_mock=False)
        m.commit(tok)
        # a cost.call (reservation) and a cost.confirm (reconciliation) were appended
        rows = led._raw((cost_ledger.COST_EVENT, cost_ledger.CONFIRM_EVENT))
        events = [ev for ev, _m, _ts in rows]
        self.assertIn(cost_ledger.COST_EVENT, events)
        self.assertIn(cost_ledger.CONFIRM_EVENT, events)


if __name__ == "__main__":
    unittest.main()

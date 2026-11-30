"""QA — AFF-KD-001 cost metering + budget guard (Phase 1). Reuses runtime.cost_ledger (SQLite)."""
import os
import sqlite3
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

from kalodata.metering import KalodataMeter       # noqa: E402
from kalodata.errors import BudgetError           # noqa: E402
import cost_ledger                                 # noqa: E402


def _ledger():
    conn = sqlite3.connect(":memory:")
    led = cost_ledger.CostLedger(conn)
    led.init_schema()
    return led


class TestKdMetering(unittest.TestCase):
    def test_mock_fetch_is_zero_cost(self):
        led = _ledger()
        m = KalodataMeter(led, budget_usd=0.0)
        cid = m.record_fetch("product_ranking", estimated_usd=0.0, is_mock=True)
        self.assertIsNotNone(cid)
        self.assertEqual(m.spent_estimate, 0.0)   # mock never spends

    def test_no_ledger_is_noop(self):
        m = KalodataMeter(None, budget_usd=5.0)
        self.assertIsNone(m.record_fetch("shop_ranking", estimated_usd=0.0))

    def test_budget_guard_blocks_unfunded_paid_call(self):
        m = KalodataMeter(None, budget_usd=0.0)
        with self.assertRaises(BudgetError):
            m.record_fetch("product_ranking", estimated_usd=0.01, is_mock=False)

    def test_budget_ceiling_enforced(self):
        m = KalodataMeter(None, budget_usd=0.05)
        m.record_fetch("product_ranking", estimated_usd=0.03, is_mock=False)
        with self.assertRaises(BudgetError):
            m.record_fetch("product_ranking", estimated_usd=0.03, is_mock=False)  # 0.06 > 0.05
        self.assertAlmostEqual(m.spent_estimate, 0.03)

    def test_within_budget_passes(self):
        m = KalodataMeter(None, budget_usd=1.0)
        m.record_fetch("video_ranking", estimated_usd=0.2, is_mock=False)
        m.record_fetch("video_ranking", estimated_usd=0.2, is_mock=False)
        self.assertAlmostEqual(m.spent_estimate, 0.4)


if __name__ == "__main__":
    unittest.main()

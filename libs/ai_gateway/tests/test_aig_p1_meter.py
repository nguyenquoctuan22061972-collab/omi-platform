"""AIG-P1 acceptance — AIUsageMeter/AIUsageLedger contracts (independent of CostGuard/Kalodata)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.meter import AIUsageMeter, AIUsageLedger, PERSISTENCE_IMPLEMENTED  # noqa: E402
from libs.ai_gateway.errors import BudgetError, ConfigError  # noqa: E402


class TestMeter(unittest.TestCase):
    def test_persistence_not_implemented_in_p1(self):
        self.assertFalse(PERSISTENCE_IMPLEMENTED)

    def test_zero_cost_is_free(self):
        m = AIUsageMeter(budget_usd=0.0)
        t = m.reserve("openai", "gpt-x", 0.0)
        m.commit(t)
        self.assertEqual(m.spent_estimate, 0.0)

    def test_reserve_commit_bills_actual(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.10)
        self.assertAlmostEqual(m.reserved_estimate, 0.10)
        m.commit(t, actual_usd=0.08, usage={"input_tokens": 10, "output_tokens": 20, "total_tokens": 30})
        self.assertAlmostEqual(m.spent_estimate, 0.08)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_budget_block_is_hard_stop(self):
        m = AIUsageMeter(budget_usd=0.05)
        with self.assertRaises(BudgetError):
            m.reserve("openai", "gpt-x", 0.10)

    def test_no_budget_rejects_paid_call(self):
        m = AIUsageMeter(budget_usd=0.0)
        with self.assertRaises(BudgetError):
            m.reserve("openai", "gpt-x", 0.01)

    def test_invalid_price_rejected(self):
        m = AIUsageMeter(budget_usd=1.0)
        for bad in (-1.0, float("nan"), float("inf")):
            with self.assertRaises(ConfigError):
                m.reserve("openai", "gpt-x", bad)

    def test_settle_uncertain_counts_conservatively_and_idempotent(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.20)
        m.settle_uncertain(t)
        self.assertAlmostEqual(m.spent_estimate, 0.20)  # counted as possibly billed
        m.settle_uncertain(t)  # idempotent (token already popped)
        self.assertAlmostEqual(m.spent_estimate, 0.20)

    def test_release_not_billed(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.20)
        m.release(t)
        self.assertEqual(m.spent_estimate, 0.0)

    def test_ledger_append_only_two_rows(self):
        led = AIUsageLedger()
        m = AIUsageMeter(led, budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.10, metadata={"run_id": "r1"})
        m.commit(t, actual_usd=0.09, usage={"input_tokens": 1, "output_tokens": 2, "total_tokens": 3})
        rows = led.rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].phase, "reserve")
        self.assertEqual(rows[0].usage_source, "RESERVED")
        self.assertEqual(rows[1].phase, "reconcile")
        self.assertEqual(rows[1].usage_source, "PROVIDER_REPORTED")
        self.assertEqual(rows[1].total_tokens, 3)

    def test_invalid_budget_rejected(self):
        with self.assertRaises(ConfigError):
            AIUsageMeter(budget_usd=-1.0)


if __name__ == "__main__":
    unittest.main()

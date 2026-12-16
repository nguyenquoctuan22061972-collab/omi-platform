"""AIG-P1.1 CTO fix #4 — AIUsageMeter.commit validates actual_usd and never loses the reservation on bad input."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.meter import AIUsageMeter, AIUsageLedger  # noqa: E402
from libs.ai_gateway.errors import ConfigError  # noqa: E402

_BAD = (-1.0, -0.0001, float("nan"), float("inf"), float("-inf"))


class TestMeterActualUsdValidation(unittest.TestCase):
    def test_bad_actual_rejected_and_reservation_preserved(self):
        for bad in _BAD:
            m = AIUsageMeter(budget_usd=1.0)
            t = m.reserve("openai", "gpt-x", 0.10)
            with self.assertRaises(ConfigError, msg=f"should reject actual_usd={bad!r}"):
                m.commit(t, actual_usd=bad)
            # reservation NOT lost — still outstanding, nothing committed.
            self.assertAlmostEqual(m.reserved_estimate, 0.10, msg=f"reservation lost for {bad!r}")
            self.assertEqual(m.spent_estimate, 0.0)
            # caller can still reconcile correctly afterwards (retry path works).
            m.commit(t, actual_usd=0.08)
            self.assertAlmostEqual(m.spent_estimate, 0.08)
            self.assertEqual(m.reserved_estimate, 0.0)

    def test_bad_actual_can_be_settled_after_rejection(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.20)
        with self.assertRaises(ConfigError):
            m.commit(t, actual_usd=float("nan"))
        # still reservable → settle_uncertain works on the intact reservation.
        m.settle_uncertain(t)
        self.assertAlmostEqual(m.spent_estimate, 0.20)

    def test_bool_actual_rejected(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.10)
        with self.assertRaises(ConfigError):
            m.commit(t, actual_usd=True)   # bool is not a valid USD amount
        self.assertAlmostEqual(m.reserved_estimate, 0.10)

    def test_zero_actual_is_valid(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.10)
        m.commit(t, actual_usd=0.0)        # a genuine zero-cost reconciliation is allowed
        self.assertEqual(m.spent_estimate, 0.0)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_none_actual_defaults_to_reserved(self):
        m = AIUsageMeter(budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.10)
        m.commit(t)                        # None → bill the reserved estimate
        self.assertAlmostEqual(m.spent_estimate, 0.10)

    def test_invalid_actual_on_unknown_token_rejected_before_noop(self):
        m = AIUsageMeter(budget_usd=1.0)
        with self.assertRaises(ConfigError):
            m.commit("rsv_doesnotexist", actual_usd=float("inf"))

    def test_ledger_unpolluted_by_rejected_commit(self):
        led = AIUsageLedger()
        m = AIUsageMeter(led, budget_usd=1.0)
        t = m.reserve("openai", "gpt-x", 0.10)
        with self.assertRaises(ConfigError):
            m.commit(t, actual_usd=float("-inf"))
        # Only the reserve row exists; no reconcile row was written for the rejected commit.
        rows = led.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].phase, "reserve")


if __name__ == "__main__":
    unittest.main()

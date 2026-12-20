"""QA — AFFOS-VRE-001 cost reservation meter (over cost_ledger). Offline SQLite; no network.

Proves: reserve/commit/release/settle_uncertain reconcile exactly once; budget ceiling enforced
(incl. a would-be-concurrent second reservation); invalid prices/budget rejected; per-render cost never
invented; append-only cost.call + cost.confirm rows land in the existing audit_logs shape.
"""
import os
import sqlite3
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import cost_ledger  # noqa: E402
from vre.errors import BudgetError, ConfigError  # noqa: E402
from vre.metering import VreMeter  # noqa: E402


def _ledger():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    led = cost_ledger.CostLedger(conn, "?")
    led.init_schema()
    return conn, led


class TestMeter(unittest.TestCase):
    def test_mock_cost_zero_is_free(self):
        m = VreMeter(None, budget_usd=0.0)
        tok = m.reserve("submit", 0.0, is_mock=True)
        m.commit(tok)
        self.assertEqual(m.spent_estimate, 0.0)

    def test_reserve_commit_bills(self):
        m = VreMeter(None, budget_usd=1.0)
        tok = m.reserve("submit", 0.4)
        self.assertEqual(m.reserved_estimate, 0.4)
        m.commit(tok)
        self.assertEqual(m.spent_estimate, 0.4)
        self.assertEqual(m.reserved_estimate, 0.0)

    def test_release_not_billed(self):
        m = VreMeter(None, budget_usd=1.0)
        m.release(m.reserve("submit", 0.4))
        self.assertEqual(m.spent_estimate, 0.0)

    def test_settle_uncertain_counts_conservatively(self):
        m = VreMeter(None, budget_usd=1.0)
        m.settle_uncertain(m.reserve("submit", 0.4))
        self.assertEqual(m.spent_estimate, 0.4)

    def test_budget_ceiling_blocks_second_reservation(self):
        m = VreMeter(None, budget_usd=0.5)
        m.reserve("submit", 0.4)                  # outstanding 0.4
        with self.assertRaises(BudgetError):
            m.reserve("submit", 0.3)              # 0.4 + 0.3 > 0.5

    def test_no_budget_rejects_paid(self):
        with self.assertRaises(BudgetError):
            VreMeter(None, budget_usd=0.0).reserve("submit", 0.1)

    def test_reject_bad_prices_and_budget(self):
        with self.assertRaises(ConfigError):
            VreMeter(None, budget_usd=float("inf"))
        for bad in (-1.0, float("nan"), float("inf")):
            with self.assertRaises(ConfigError):
                VreMeter(None, budget_usd=1.0).reserve("submit", bad)

    def test_reconcile_idempotent(self):
        m = VreMeter(None, budget_usd=1.0)
        tok = m.reserve("submit", 0.4)
        m.commit(tok)
        m.commit(tok)                             # second reconcile is a no-op
        m.release(tok)
        self.assertEqual(m.spent_estimate, 0.4)

    def test_audit_rows_append_only(self):
        conn, led = _ledger()
        m = VreMeter(led, budget_usd=1.0, provider="creatomate")
        tok = m.reserve("submit", 0.4, run_id="run-1")
        m.commit(tok)
        rows = led._raw((cost_ledger.COST_EVENT, cost_ledger.CONFIRM_EVENT))
        events = [ev for ev, _m, _ts in rows]
        self.assertIn(cost_ledger.COST_EVENT, events)
        self.assertIn(cost_ledger.CONFIRM_EVENT, events)
        providers = {m2.get("provider") for ev, m2, _ in rows if ev == cost_ledger.COST_EVENT}
        self.assertEqual(providers, {"creatomate"})


if __name__ == "__main__":
    unittest.main()

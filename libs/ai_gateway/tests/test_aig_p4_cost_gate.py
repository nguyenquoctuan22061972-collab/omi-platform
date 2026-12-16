import os, sys, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))
from libs.ai_gateway.cost_gate import CostGate, ModelPrice, execute_with_cost_gate
from libs.ai_gateway.contract import AIRequest
from libs.ai_gateway.errors import BudgetError, ConfigError, ProviderDisabledError

PRICE = {("openai", "gpt-test"): ModelPrice(1.0, 2.0),
         ("anthropic", "claude-test"): ModelPrice(1.0, 2.0)}

def gate(**kw):
    base = dict(total_budget_usd=1.0, provider_budgets_usd={"openai": .50},
                per_request_max_usd=.30, price_book=PRICE)
    base.update(kw)
    return CostGate(**base)

class TestAIGP4CostGate(unittest.TestCase):
    def reserve(self, g, provider="openai", model="gpt-test", inp=100000, out=0):
        return g.reserve(provider, model, input_tokens=inp, max_output_tokens=out)

    def test_unknown_model_price_fails_closed(self):
        with self.assertRaises(ConfigError): self.reserve(gate(), model="unknown")

    def test_per_request_cap(self):
        with self.assertRaises(BudgetError): self.reserve(gate(), inp=400000)

    def test_provider_cap(self):
        g = gate()
        self.reserve(g, inp=200000); self.reserve(g, inp=200000)
        with self.assertRaises(BudgetError): self.reserve(g, inp=200000)

    def test_total_cap(self):
        g = gate(total_budget_usd=.25, provider_budgets_usd={})
        self.reserve(g, inp=100000); self.reserve(g, inp=100000)
        with self.assertRaises(BudgetError): self.reserve(g, inp=100000)

    def test_atomic_concurrent_reservations_never_exceed_budget(self):
        g = gate(total_budget_usd=.20, provider_budgets_usd={})
        barrier = threading.Barrier(21); accepted=[]; lock=threading.Lock()
        def worker():
            barrier.wait()
            try: token=self.reserve(g, inp=100000)
            except BudgetError: token=None
            with lock: accepted.append(token)
        threads=[threading.Thread(target=worker) for _ in range(20)]
        for t in threads: t.start()
        barrier.wait()
        for t in threads: t.join(2)
        self.assertEqual(sum(x is not None for x in accepted), 2)
        self.assertAlmostEqual(g.snapshot()["reserved_usd"], .2)

    def test_kill_switch_blocks_before_transport_stage(self):
        g=gate(); g.set_enabled(False, reason="emergency")
        with self.assertRaises(ProviderDisabledError): self.reserve(g)
        self.assertEqual(g.snapshot()["reserved_usd"], 0)

    def test_release_for_confirmed_not_sent(self):
        g=gate(); t=self.reserve(g); g.reconcile(t, outcome="not_sent")
        self.assertEqual(g.snapshot()["committed_usd"], 0)
        self.assertEqual(g.snapshot()["reserved_usd"], 0)

    def test_uncertain_is_charged_conservatively(self):
        g=gate(); t=self.reserve(g); g.reconcile(t, outcome="uncertain")
        self.assertAlmostEqual(g.snapshot()["committed_usd"], .1)

    def test_actual_overrun_trips_kill_switch(self):
        g=gate(); t=self.reserve(g); g.reconcile(t, actual_usd=.4)
        self.assertFalse(g.enabled)
        self.assertAlmostEqual(g.snapshot()["committed_usd"], .4)

    def test_audit_is_append_only_snapshot(self):
        g=gate(); t=self.reserve(g); g.reconcile(t, outcome="not_sent")
        rows=g.audit(); self.assertEqual([r["event"] for r in rows], ["reserved", "reconciled"])
        rows[0]["event"]="tampered"
        self.assertEqual(g.audit()[0]["event"], "reserved")

    def test_gate_rejection_happens_before_transport_invocation(self):
        g=gate()
        calls=[]
        req=AIRequest(provider="openai", model="unknown", messages=[])
        with self.assertRaises(ConfigError):
            execute_with_cost_gate(g, req, lambda r: calls.append(r), input_tokens=10, max_output_tokens=10)
        self.assertEqual(calls, [])

    def test_invalid_provider_cost_fails_closed_and_settles_reservation(self):
        g=gate()
        req=AIRequest(provider="openai", model="gpt-test", messages=[])
        class Result:
            cost={"actual_usd": float("nan")}
            usage={"input_tokens": 100000}
        with self.assertRaises(ConfigError):
            execute_with_cost_gate(g, req, lambda r: Result(), input_tokens=100000, max_output_tokens=0)
        snap=g.snapshot()
        self.assertFalse(snap["enabled"])
        self.assertEqual(snap["reserved_usd"], 0)
        self.assertAlmostEqual(snap["committed_usd"], .1)
        self.assertEqual(g.audit()[-1]["event"], "settlement_rejected")

    def test_transport_failure_is_settled_uncertain(self):
        g=gate()
        req=AIRequest(provider="openai", model="gpt-test", messages=[])
        def fail(_): raise TimeoutError("mock timeout")
        with self.assertRaises(TimeoutError):
            execute_with_cost_gate(g, req, fail, input_tokens=100000, max_output_tokens=0)
        self.assertAlmostEqual(g.snapshot()["committed_usd"], .1)
        self.assertEqual(g.snapshot()["reserved_usd"], 0)

    def test_bad_token_counts_and_money_rejected(self):
        g=gate()
        with self.assertRaises(ConfigError): g.reserve("openai", "gpt-test", input_tokens=True, max_output_tokens=0)
        with self.assertRaises(ConfigError): g.reconcile("x", actual_usd=float("nan"))

if __name__ == "__main__": unittest.main()

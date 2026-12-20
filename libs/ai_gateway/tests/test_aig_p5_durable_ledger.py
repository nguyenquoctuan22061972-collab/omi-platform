import multiprocessing as mp
import os
import tempfile
import threading
import unittest

from libs.ai_gateway.durable_cost_ledger import DurableCostLedger
from libs.ai_gateway.cost_gate_router import CostGatedRouter, CostGatedAIRouterAdapter
from libs.ai_gateway.errors import BudgetError, ConfigError, ProviderDisabledError

class Price:
    input_usd_per_million = 1.0
    output_usd_per_million = 2.0

PRICES = {("openai", "gpt-test"): Price(), ("anthropic", "claude-test"): Price()}

def _reserve_process(path, barrier, results):
    ledger = DurableCostLedger(path, total_budget_usd=.20, per_request_max_usd=.30,
                               price_book=PRICES)
    barrier.wait()
    try:
        results.put(ledger.reserve("openai", "gpt-test", input_tokens=100000, max_output_tokens=0))
    except BudgetError:
        results.put(None)

class TestDurableLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.db = os.path.join(self.tmp.name, "ledger.sqlite")
        self.g = DurableCostLedger(self.db, total_budget_usd=1, per_request_max_usd=.30,
                                   provider_budgets_usd={"openai":.50}, price_book=PRICES)
    def tearDown(self): self.tmp.cleanup()
    def reserve(self, g=None):
        return (g or self.g).reserve("openai", "gpt-test", input_tokens=100000, max_output_tokens=0)
    def test_open_reservation_survives_restart_and_blocks_overcommit(self):
        self.reserve()
        reopened=DurableCostLedger(self.db,total_budget_usd=1,per_request_max_usd=.3,
                                   provider_budgets_usd={"openai":.5},price_book=PRICES)
        self.assertAlmostEqual(reopened.snapshot()["reserved_usd"],.1)
        for _ in range(4): reopened.reserve("openai","gpt-test",input_tokens=100000,max_output_tokens=0)
        with self.assertRaises(BudgetError): reopened.reserve("openai","gpt-test",input_tokens=100000,max_output_tokens=0)

    def test_persistence_across_reopen(self):
        t=self.reserve(); self.g.reconcile(t, actual_usd=.12)
        reopened=DurableCostLedger(self.db,total_budget_usd=99,per_request_max_usd=99,price_book=PRICES)
        self.assertAlmostEqual(reopened.snapshot()["committed_usd"],.12)
        self.assertEqual(len(reopened.audit()),2)
    def test_atomic_budget_across_processes(self):
        concurrent_db = os.path.join(self.tmp.name, "concurrent.sqlite")
        DurableCostLedger(concurrent_db, total_budget_usd=.20, per_request_max_usd=.30,
                          price_book=PRICES)
        ctx=mp.get_context("spawn")
        barrier=ctx.Barrier(8); q=ctx.Queue()
        ps=[ctx.Process(target=_reserve_process,args=(concurrent_db,barrier,q)) for _ in range(8)]
        for p in ps:p.start()
        for p in ps:p.join(15)
        self.assertTrue(all(p.exitcode==0 for p in ps))
        vals=[q.get(timeout=2) for _ in ps]
        self.assertEqual(sum(v is not None for v in vals),2)
        concurrent = DurableCostLedger(concurrent_db,total_budget_usd=.2,per_request_max_usd=.3,price_book=PRICES)
        self.assertAlmostEqual(concurrent.snapshot()["reserved_usd"],.2)
    def test_unknown_price_and_limits_fail_closed(self):
        with self.assertRaises(ConfigError): self.g.reserve("openai","missing",input_tokens=1,max_output_tokens=1)
        with self.assertRaises(BudgetError): self.g.reserve("openai","gpt-test",input_tokens=400000,max_output_tokens=0)
    def test_kill_switch_persists(self):
        self.g.set_enabled(False,reason="incident")
        reopened=DurableCostLedger(self.db,total_budget_usd=1,per_request_max_usd=.3,price_book=PRICES)
        with self.assertRaises(ProviderDisabledError): self.reserve(reopened)
    def test_reconcile_idempotent_and_restart_safe(self):
        t=self.reserve(); self.g.reconcile(t,actual_usd=.11); self.g.reconcile(t,actual_usd=.11)
        self.assertAlmostEqual(self.g.snapshot()["committed_usd"],.11)
        with self.assertRaises(ConfigError): self.g.reconcile(t,outcome="not_sent")
    def test_uncertain_is_conservative_and_audited(self):
        t=self.reserve(); self.g.reconcile(t,outcome="uncertain")
        self.assertAlmostEqual(self.g.snapshot()["committed_usd"],.1)
        self.assertEqual(self.g.audit()[-1]["outcome"],"uncertain")
    def test_invalid_cost_settles_and_trips_kill_switch(self):
        t=self.reserve()
        with self.assertRaises(ConfigError): self.g.reconcile(t,actual_usd=float("nan"))
        self.assertFalse(self.g.enabled); self.assertAlmostEqual(self.g.snapshot()["committed_usd"],.1)
    def test_router_gate_blocks_before_dispatch(self):
        router=CostGatedRouter(self.g,token_estimator=lambda r:{"input_tokens":400000,"max_output_tokens":0})
        class Req: provider="openai"; model="gpt-test"; metadata={}
        calls=[]
        with self.assertRaises(BudgetError): router.execute_attempt(Req(),lambda r:calls.append(r))
        self.assertEqual(calls,[])
    def test_router_each_fallback_attempt_is_reserved(self):
        router=CostGatedRouter(self.g,token_estimator=lambda r:{"input_tokens":100000,"max_output_tokens":0})
        class Req: provider="openai"; model="gpt-test"; metadata={}
        class Result: cost={"actual_usd":.1}; usage={"input_tokens":100000}
        router.execute_attempt(Req(),lambda r:Result())
        self.assertEqual([x["event"] for x in self.g.audit()], ["reserved","reconciled"])
    def test_existing_airouter_plan_uses_gate_for_each_fallback_attempt(self):
        # Existing AIRouter contract is represented by its dry-run route plan.
        class ExistingAIRouter:
            def route(self, prompt):
                return {"ready":True,"primary":"openai","fallback":["claude"],"retries":0}
        adapter=CostGatedAIRouterAdapter(self.g,token_estimator=lambda r:{"input_tokens":100000,"max_output_tokens":0})
        class Result: cost={"actual_usd":.1}; usage={"input_tokens":100000}
        class Request:
            def __init__(self,p,m): self.provider=p; self.model=m; self.metadata={}
        seen=[]
        def openai_dispatch(r): seen.append(r.provider); raise TimeoutError("mock timeout")
        def claude_dispatch(r): seen.append(r.provider); return Result()
        out=adapter.execute_plan(ExistingAIRouter(),"hello",request_factory=Request,
            dispatch_by_provider={"openai":openai_dispatch,"claude":claude_dispatch},
            models_by_provider={"openai":"gpt-test","claude":"claude-test"})
        self.assertIsInstance(out,Result)
        self.assertEqual(seen,["openai","anthropic"])
        self.assertEqual([r["event"] for r in self.g.audit()],
                         ["reserved","reconciled","reserved","reconciled"])

    def test_audit_rows_are_database_enforced_append_only(self):
        self.reserve()
        conn = self.g._connect()
        try:
            with self.assertRaises(Exception):
                conn.execute("UPDATE ledger_audit SET event='tampered' WHERE seq=1")
            with self.assertRaises(Exception):
                conn.execute("DELETE FROM ledger_audit WHERE seq=1")
        finally:
            conn.close()

    def test_budget_denial_is_terminal_and_never_falls_back(self):
        adapter=CostGatedAIRouterAdapter(self.g,token_estimator=lambda r:{"input_tokens":400000,"max_output_tokens":0})
        class ExistingAIRouter:
            def route(self,prompt): return {"ready":True,"primary":"openai","fallback":["claude"],"retries":1}
        class Request:
            def __init__(self,p,m): self.provider=p; self.model=m; self.metadata={}
        calls=[]
        with self.assertRaises(BudgetError):
            adapter.execute_plan(ExistingAIRouter(),"hello",request_factory=Request,
                dispatch_by_provider={"openai":lambda r:calls.append("openai"),"claude":lambda r:calls.append("claude")},
                models_by_provider={"openai":"gpt-test","claude":"claude-test"})
        self.assertEqual(calls,[])

    def test_not_sent_releases_reservation(self):
        t=self.reserve(); self.g.reconcile(t,outcome="not_sent")
        self.assertEqual(self.g.snapshot()["reserved_usd"],0)
        self.assertEqual(self.g.snapshot()["committed_usd"],0)

    def test_invalid_usage_payload_settles_conservatively_and_trips_kill_switch(self):
        t=self.reserve()
        with self.assertRaises(ConfigError):
            self.g.reconcile(t, actual_usd=.1, usage={"tokens": float("nan")})
        self.assertFalse(self.g.enabled)
        snap=self.g.snapshot()
        self.assertAlmostEqual(snap["committed_usd"], .1)
        self.assertEqual(snap["reserved_usd"], 0)
        self.assertEqual(self.g.audit()[-1]["reason"], "invalid_usage_payload")

    def test_router_rejects_estimator_missing_required_key_even_with_extra_key(self):
        router=CostGatedRouter(self.g, token_estimator=lambda r:{"input_tokens":1000,"unexpected":1})
        class Req: provider="openai"; model="gpt-test"; metadata={}
        calls=[]
        with self.assertRaises(ValueError):
            router.execute_attempt(Req(), lambda r:calls.append(r))
        self.assertEqual(calls, [])
        self.assertEqual(self.g.snapshot()["reserved_usd"], 0)

if __name__ == "__main__": unittest.main()

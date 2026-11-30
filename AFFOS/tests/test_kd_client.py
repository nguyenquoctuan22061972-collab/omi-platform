"""QA — AFF-KD-001 live client machinery is INERT and gated (Phase 2).

No real network: the operator transport is a fake. Proves the client refuses when disabled / without
a transport, and that WHEN fully configured the machinery (auth, pagination, retry, error-classify,
row extraction) works against the injected transport — still zero real cost.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                   # noqa: E402
from kalodata.config import load_config, EndpointSpec           # noqa: E402
from kalodata.client import LiveKalodataClient, RawHttpResponse  # noqa: E402
from kalodata.errors import ProviderDisabledError, ConfigError, AuthError  # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "secretval",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(
    path="/v1/product/rank", field_map={"entity_id": "id", "gmv_estimated": "gmv"}, rows_path="data.rows")}


def _cfg(env=READY_ENV, spec=SPEC):
    return load_config(env=env, endpoints=spec)


class TestLiveClientInert(unittest.TestCase):
    def test_refuses_without_transport(self):
        c = LiveKalodataClient(_cfg(), transport=None, env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(ProviderDisabledError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))

    def test_refuses_when_disabled(self):
        c = LiveKalodataClient(_cfg(env={}), transport=lambda req: RawHttpResponse(200, {}),
                               env={}, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))

    def test_refuses_unverified_endpoint(self):
        c = LiveKalodataClient(_cfg(spec={contracts.PRODUCT_RANKING: EndpointSpec()}),
                               transport=lambda req: RawHttpResponse(200, {}),
                               env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))


class TestLiveClientMachinery(unittest.TestCase):
    def test_happy_path_via_fake_transport(self):
        seen = {}
        def transport(req):
            seen["url"] = req.url
            seen["auth"] = req.headers.get("Authorization")
            return RawHttpResponse(200, {"data": {"rows": [{"id": "X1", "gmv": 500}]},
                                         "next_cursor": "page:2"})
        c = LiveKalodataClient(_cfg(), transport=transport, env=READY_ENV, sleeper=lambda s: None)
        r = c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING, page=1))
        self.assertFalse(r.is_mock)
        self.assertEqual(r.rows, [{"id": "X1", "gmv": 500}])     # raw rows (normalize happens later)
        self.assertEqual(r.next_cursor, "page:2")
        self.assertEqual(seen["url"], "https://provider.invalid/v1/product/rank")
        self.assertEqual(seen["auth"], "Bearer secretval")       # credential read by name at call time

    def test_429_then_200_retries(self):
        calls = {"n": 0}
        def transport(req):
            calls["n"] += 1
            if calls["n"] == 1:
                return RawHttpResponse(429)
            return RawHttpResponse(200, {"data": {"rows": []}})
        c = LiveKalodataClient(_cfg(), transport=transport, env=READY_ENV, sleeper=lambda s: None)
        r = c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(calls["n"], 2)
        self.assertEqual(r.rows, [])

    def test_403_raises_auth_error(self):
        c = LiveKalodataClient(_cfg(), transport=lambda req: RawHttpResponse(403),
                               env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(AuthError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))


class TestBudgetEnforcement(unittest.TestCase):
    """KD-REV-02: a paid request cannot bypass the budget guard."""

    def _meter(self, budget):
        from kalodata.metering import KalodataMeter
        return KalodataMeter(None, budget_usd=budget)

    def test_over_budget_refused_before_any_call(self):
        from kalodata.errors import BudgetError
        env = dict(READY_ENV, KALODATA_BUDGET_USD="0.005")   # ceiling below the 0.01 unit cost
        called = {"n": 0}
        def transport(req):
            called["n"] += 1
            return RawHttpResponse(200, {"data": {"rows": []}})
        c = LiveKalodataClient(_cfg(env=env), transport=transport, env=env,
                               meter=self._meter(0.005), sleeper=lambda s: None)
        with self.assertRaises(BudgetError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(called["n"], 0)                      # guard fired BEFORE the network call

    def test_unpriced_live_call_refused(self):
        # No evidence-based unit cost configured -> cannot meter -> refuse (no hardcoded price).
        env = {k: v for k, v in READY_ENV.items() if k != "KALODATA_COST_PER_REQUEST_USD"}
        called = {"n": 0}
        def transport(req):
            called["n"] += 1
            return RawHttpResponse(200, {"data": {"rows": []}})
        c = LiveKalodataClient(_cfg(env=env), transport=transport, env=env, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(called["n"], 0)

    def test_records_live_usage_after_success(self):
        meter = self._meter(10.0)
        c = LiveKalodataClient(_cfg(), transport=lambda req: RawHttpResponse(200, {"data": {"rows": []}}),
                               env=READY_ENV, meter=meter, sleeper=lambda s: None)
        c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertAlmostEqual(meter.spent_estimate, 0.01)    # live usage recorded (not mock/zero)

    def test_budget_depletes_across_calls(self):
        from kalodata.errors import BudgetError
        env = dict(READY_ENV, KALODATA_BUDGET_USD="0.015")    # room for exactly one 0.01 call
        meter = self._meter(0.015)
        c = LiveKalodataClient(_cfg(env=env), transport=lambda req: RawHttpResponse(200, {"data": {"rows": []}}),
                               env=env, meter=meter, sleeper=lambda s: None)
        c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))        # 0.01 spent
        with self.assertRaises(BudgetError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))    # 0.02 > 0.015


if __name__ == "__main__":
    unittest.main()

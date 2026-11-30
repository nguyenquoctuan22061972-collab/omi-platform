"""QA — AFF-KD-001 live client machinery: inert, gated, budget-enforced (Phase 2; R2 contract).

No real network: the operator transport is a fake, now cancellable `(req, cancel)`. Proves the client
refuses when disabled / without a transport / with a non-cancellable transport, and that when fully
configured the machinery (auth, pagination, retry, error-classify, row extraction, budget) works.
"""
import os
import sys
import threading
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                                               # noqa: E402
from kalodata.config import load_config, EndpointSpec                        # noqa: E402
from kalodata.client import (LiveKalodataClient, RawHttpResponse,            # noqa: E402
                             CancellableHttpTransport)
from kalodata.metering import KalodataMeter                                  # noqa: E402
from kalodata.errors import (ProviderDisabledError, ConfigError, AuthError,  # noqa: E402
                             BudgetError)

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "secretval",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10",
             "KALODATA_COST_PER_REQUEST_USD": "0.01"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(
    path="/v1/product/rank", field_map={"entity_id": "id", "gmv_estimated": "gmv"}, rows_path="data.rows")}


def _cfg(env=READY_ENV, spec=SPEC):
    return load_config(env=env, endpoints=spec)


def ct(fn):
    """Wrap a (req, cancel) -> RawHttpResponse function as a cancellable transport."""
    return CancellableHttpTransport(fn)


class TestLiveClientInert(unittest.TestCase):
    def test_refuses_without_transport(self):
        c = LiveKalodataClient(_cfg(), transport=None, env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(ProviderDisabledError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))

    def test_refuses_non_cancellable_transport(self):
        # A bare function without cancellable=True is refused for live execution (KD-R2-03).
        c = LiveKalodataClient(_cfg(), transport=lambda req, cancel: RawHttpResponse(200, {}),
                               env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))

    def test_refuses_when_disabled(self):
        c = LiveKalodataClient(_cfg(env={}), transport=ct(lambda req, cancel: RawHttpResponse(200, {})),
                               env={}, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))

    def test_refuses_unverified_endpoint(self):
        c = LiveKalodataClient(_cfg(spec={contracts.PRODUCT_RANKING: EndpointSpec()}),
                               transport=ct(lambda req, cancel: RawHttpResponse(200, {})),
                               env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))


class TestLiveClientMachinery(unittest.TestCase):
    def test_happy_path(self):
        seen = {}
        def transport(req, cancel):
            seen["url"] = req.url
            seen["auth"] = req.headers.get("Authorization")
            seen["timeout"] = req.timeout_seconds
            return RawHttpResponse(200, {"data": {"rows": [{"id": "X1", "gmv": 500}]},
                                         "next_cursor": "page:2"})
        c = LiveKalodataClient(_cfg(), transport=ct(transport), env=READY_ENV, sleeper=lambda s: None)
        r = c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING, page=1))
        self.assertFalse(r.is_mock)
        self.assertEqual(r.rows, [{"id": "X1", "gmv": 500}])
        self.assertEqual(r.next_cursor, "page:2")
        self.assertEqual(seen["url"], "https://provider.invalid/v1/product/rank")
        self.assertEqual(seen["auth"], "Bearer secretval")

    def test_429_then_200_retries(self):
        calls = {"n": 0}
        def transport(req, cancel):
            calls["n"] += 1
            if calls["n"] == 1:
                return RawHttpResponse(429)
            return RawHttpResponse(200, {"data": {"rows": []}})
        c = LiveKalodataClient(_cfg(), transport=ct(transport), env=READY_ENV, sleeper=lambda s: None)
        r = c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(calls["n"], 2)
        self.assertEqual(r.rows, [])

    def test_403_raises_auth_error(self):
        c = LiveKalodataClient(_cfg(), transport=ct(lambda req, cancel: RawHttpResponse(403)),
                               env=READY_ENV, sleeper=lambda s: None)
        with self.assertRaises(AuthError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))


class TestBudgetEnforcement(unittest.TestCase):
    """KD-R2-02: a paid request cannot bypass the budget guard."""

    def _meter(self, budget):
        return KalodataMeter(None, budget_usd=budget)

    def test_over_budget_refused_before_any_call(self):
        env = dict(READY_ENV, KALODATA_BUDGET_USD="0.005")
        called = {"n": 0}
        def transport(req, cancel):
            called["n"] += 1
            return RawHttpResponse(200, {"data": {"rows": []}})
        c = LiveKalodataClient(_cfg(env=env), transport=ct(transport), env=env,
                               meter=self._meter(0.005), sleeper=lambda s: None)
        with self.assertRaises(BudgetError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(called["n"], 0)

    def test_unpriced_live_call_refused(self):
        env = {k: v for k, v in READY_ENV.items() if k != "KALODATA_COST_PER_REQUEST_USD"}
        called = {"n": 0}
        def transport(req, cancel):
            called["n"] += 1
            return RawHttpResponse(200, {"data": {"rows": []}})
        c = LiveKalodataClient(_cfg(env=env), transport=ct(transport), env=env, sleeper=lambda s: None)
        with self.assertRaises(ConfigError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertEqual(called["n"], 0)

    def test_records_live_usage_after_success(self):
        meter = self._meter(10.0)
        c = LiveKalodataClient(_cfg(), transport=ct(lambda req, cancel: RawHttpResponse(200, {"data": {"rows": []}})),
                               env=READY_ENV, meter=meter, sleeper=lambda s: None)
        c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertAlmostEqual(meter.spent_estimate, 0.01)
        self.assertEqual(meter.reserved_estimate, 0.0)       # reservation reconciled

    def test_failure_settles_conservatively(self):
        # A 403 after reservation -> settle_uncertain -> counted as spent (never under-counts budget).
        meter = self._meter(10.0)
        c = LiveKalodataClient(_cfg(), transport=ct(lambda req, cancel: RawHttpResponse(403)),
                               env=READY_ENV, meter=meter, sleeper=lambda s: None)
        with self.assertRaises(AuthError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        self.assertAlmostEqual(meter.spent_estimate, 0.01)   # conservative accounting
        self.assertEqual(meter.reserved_estimate, 0.0)

    def test_budget_depletes_across_calls(self):
        env = dict(READY_ENV, KALODATA_BUDGET_USD="0.015")
        meter = self._meter(0.015)
        c = LiveKalodataClient(_cfg(env=env), transport=ct(lambda req, cancel: RawHttpResponse(200, {"data": {"rows": []}})),
                               env=env, meter=meter, sleeper=lambda s: None)
        c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))
        with self.assertRaises(BudgetError):
            c.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING))


if __name__ == "__main__":
    unittest.main()

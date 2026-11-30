"""QA — AFF-KD-001 intelligence layer: transparent, configurable, estimate-only (Phase 3)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts, intelligence, normalize     # noqa: E402
from kalodata.mock_provider import MockKalodataProvider      # noqa: E402


def _products(n=10):
    resp = MockKalodataProvider().fetch(
        contracts.Query(capability=contracts.PRODUCT_RANKING, market="VN", page_size=n))
    return normalize.normalize_response(resp, currency="VND")


class TestScoring(unittest.TestCase):
    def test_score_is_transparent(self):
        scored = intelligence.score_products(_products(10))
        top = scored[0]["_opportunity"]
        self.assertIn("components", top)
        self.assertIn("weights", top)
        # score equals the sum of its component contributions (auditable)
        self.assertAlmostEqual(top["score"], round(sum(top["components"].values()), 6))
        self.assertIn("not recognized revenue", top["classification"])

    def test_sorted_descending(self):
        scored = intelligence.score_products(_products(10))
        scores = [r["_opportunity"]["score"] for r in scored]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_weights_are_configurable(self):
        recs = _products(10)
        demand_only = intelligence.ScoreWeights(demand=1, margin=0, momentum=0, competition=0)
        margin_only = intelligence.ScoreWeights(demand=0, margin=1, momentum=0, competition=0)
        a = intelligence.score_products(recs, weights=demand_only)
        b = intelligence.score_products(recs, weights=margin_only)
        # demand-only top must be the record with the highest estimated GMV
        self.assertEqual(a[0]["entity_id"], max(recs, key=lambda r: r["gmv_estimated"])["entity_id"])
        # margin-only top must be the record with the highest commission rate
        self.assertEqual(b[0]["entity_id"], max(recs, key=lambda r: r["commission_rate"])["entity_id"])

    def test_refuses_unstamped_records(self):
        with self.assertRaises(ValueError):
            intelligence.score_products([{"entity_id": "x", "gmv_estimated": 1}])

    def test_momentum_zero_without_history(self):
        scored = intelligence.score_products(_products(5))
        for r in scored:
            self.assertEqual(r["_opportunity"]["components"]["momentum"], 0.0)


class TestTrend(unittest.TestCase):
    def test_growth_and_direction(self):
        t = intelligence.market_trend({"2026-09": 100.0, "2026-10": 110.0, "2026-11": 121.0})
        self.assertEqual(t["direction"], "up")
        self.assertAlmostEqual(t["latest_growth"], 0.1)
        self.assertIn("not recognized revenue", t["classification"])

    def test_zero_base_growth_is_none(self):
        t = intelligence.market_trend({"2026-10": 0.0, "2026-11": 50.0})
        self.assertIsNone(t["deltas"][0]["growth"])


class TestProjection(unittest.TestCase):
    def test_affiliate_projection_is_labelled_estimate(self):
        p = {"entity_id": "P1", "price": 100000.0, "commission_rate": 10.0}
        out = intelligence.affiliate_opportunity_estimate(p, assumed_conversion=0.02, assumed_traffic=500)
        # 500*0.02=10 orders * 100000 * 0.10 = 100000
        self.assertAlmostEqual(out["projected_commission_estimated"], 100000.0)
        self.assertIn("NOT recognized revenue", out["classification"])


if __name__ == "__main__":
    unittest.main()

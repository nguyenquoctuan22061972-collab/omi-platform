"""QA — AFF-KD-001 mock provider: all six domains, pagination, determinism (Phase 2)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                     # noqa: E402
from kalodata.mock_provider import MockKalodataProvider  # noqa: E402

CAPS = [contracts.PRODUCT_RANKING, contracts.SHOP_RANKING, contracts.CREATOR_RANKING,
        contracts.VIDEO_RANKING, contracts.LIVESTREAM_RANKING, contracts.CATEGORY_RANKING]


class TestMockProvider(unittest.TestCase):
    def setUp(self):
        self.p = MockKalodataProvider()

    def test_capabilities(self):
        self.assertEqual(set(self.p.capabilities()), set(contracts.CAPABILITIES))

    def test_all_six_domains_return_rows(self):
        for cap in CAPS:
            r = self.p.fetch(contracts.Query(capability=cap, market="VN", page_size=10))
            self.assertEqual(r.capability, cap)
            self.assertEqual(r.market, "VN")
            self.assertEqual(len(r.rows), 10)
            self.assertTrue(r.is_mock)
            for row in r.rows:
                self.assertIn("entity_id", row)
                self.assertIn("gmv_estimated", row)      # headline metric is an ESTIMATE

    def test_deterministic(self):
        q = contracts.Query(capability=contracts.PRODUCT_RANKING, market="VN", period="2026-11")
        self.assertEqual(self.p.fetch(q).rows, self.p.fetch(q).rows)

    def test_pagination_cursor(self):
        q1 = contracts.Query(capability=contracts.PRODUCT_RANKING, page=1, page_size=5)
        r1 = self.p.fetch(q1)
        self.assertEqual(r1.next_cursor, "page:2")
        r2 = self.p.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING, page=2, page_size=5))
        self.assertNotEqual(r1.rows[0]["entity_id"], r2.rows[0]["entity_id"])
        # last synthetic page has no cursor
        self.assertIsNone(self.p.fetch(
            contracts.Query(capability=contracts.PRODUCT_RANKING, page=5, page_size=5)).next_cursor)

    def test_detail_returns_one(self):
        r = self.p.fetch(contracts.Query(capability=contracts.PRODUCT_DETAIL, entity_id="SP-123"))
        self.assertEqual(len(r.rows), 1)
        self.assertEqual(r.rows[0]["entity_id"], "SP-123")

    def test_unsupported_capability_raises(self):
        with self.assertRaises(ValueError):
            self.p.fetch(contracts.Query(capability="nope"))


if __name__ == "__main__":
    unittest.main()

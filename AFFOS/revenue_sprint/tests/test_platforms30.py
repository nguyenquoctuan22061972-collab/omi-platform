"""Tests: 30-platform catalog port + honest link-builder + ingest into AFFOS repo."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "AFFOS", "core"))

from AFFOS.revenue_sprint.commerce import platforms30 as P  # noqa: E402
from data_access import Repo  # noqa: E402


class TestCatalog(unittest.TestCase):
    def test_exactly_30_unique(self):
        self.assertEqual(P.Platforms30().count(), 30)
        self.assertEqual(len(set(P.Platforms30().ids())), 30)

    def test_regions_cover_four_areas(self):
        reg = P.Platforms30().regions()
        self.assertEqual(set(reg), {"A", "EU", "US", "MENA"})
        self.assertEqual(sum(reg.values()), 30)

    def test_superset_of_legacy_5(self):
        ids = set(P.Platforms30().ids())
        for legacy in ("shopee", "amazon_us", "tiktokshop"):   # legacy 5 concepts present in 30
            self.assertIn(legacy, ids)


class TestHonestLinkBuilder(unittest.TestCase):
    def test_param_platform_auto_attaches(self):
        r = P.build_aff_link("https://www.amazon.com/dp/B000", "amazon_us", aff_id="mytag-20")
        self.assertTrue(r["ready"])
        self.assertIn("tag=mytag-20", r["link"])

    def test_param_platform_without_code_not_ready(self):
        r = P.build_aff_link("https://www.amazon.com/dp/B000", "amazon_us")
        self.assertFalse(r["ready"])
        self.assertTrue(r["warn"])

    def test_portal_network_without_pasted_link_not_ready(self):
        # Shopee is a network/portal → must paste dashboard link; never fabricated
        r = P.build_aff_link("https://shopee.vn/product/1", "shopee")
        self.assertFalse(r["ready"])
        self.assertIn("dashboard", r["warn"].lower())

    def test_portal_with_pasted_link_and_subid_ready(self):
        r = P.build_aff_link("https://s.shopee.vn/aff-real-link", "shopee",
                             aff_id="pasted", subid="yt001")
        self.assertTrue(r["ready"])
        self.assertIn("af_siteid=yt001", r["link"])

    def test_clickbank_hoplink_param(self):
        r = P.build_aff_link("https://vendor.hop.clickbank.net", "clickbank", aff_id="myacct")
        self.assertTrue(r["ready"])
        self.assertIn("hop=myacct", r["link"])


class TestIngest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(data_state="DRY_RUN")

    def test_ingest_creates_offer_campaign_tracking(self):
        prod = {"id": "P-100", "title": "Tai nghe", "price": 350000, "currency": "VND",
                "url": "https://www.amazon.com/dp/X"}
        r = P.ingest_offer(self.repo, prod, "amazon_us", commission_rate=0.04, aff_id="mytag-20")
        self.assertEqual(self.repo.count("products"), 1)
        self.assertEqual(self.repo.count("offers"), 1)
        self.assertEqual(self.repo.count("campaigns"), 1)
        self.assertEqual(self.repo.count("tracking_links"), 1)
        self.assertTrue(r["ready"])
        self.assertIn("tag=mytag-20", r["link"])
        offs = self.repo.query("SELECT data_state FROM offers")
        self.assertEqual(offs[0]["data_state"], "SEEDED")

    def test_ingest_portal_not_ready_but_recorded(self):
        prod = {"id": "P-200", "title": "Dao cao", "price": 120000, "url": "https://shopee.vn/x"}
        r = P.ingest_offer(self.repo, prod, "shopee", commission_rate=0.12)
        self.assertEqual(self.repo.count("tracking_links"), 1)   # recorded
        self.assertFalse(r["ready"])                              # but honestly not monetizable yet
        self.assertTrue(r["warn"])


if __name__ == "__main__":
    unittest.main()

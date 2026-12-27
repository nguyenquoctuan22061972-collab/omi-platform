"""Commerce engine tests (offline). Shopee sample → normalize → ingest → campaign + tracking."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "AFFOS", "core"))

from AFFOS.revenue_sprint.commerce import shopee  # noqa: E402
from data_access import Repo  # noqa: E402


class TestShopeeCommerce(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(data_state="DRY_RUN")

    def test_normalize_shape(self):
        nz = shopee.normalize(shopee.SAMPLE_CATALOG[0])
        self.assertEqual(nz["offer"]["product_id"], nz["product"]["id"])
        self.assertGreater(nz["commission_rate"], 0)
        self.assertTrue(nz["target_url"].startswith("https://shopee.vn/"))

    def test_ingest_3_to_5_products(self):
        rows = shopee.ingest_catalog(self.repo, limit=5)
        self.assertEqual(len(rows), 5)
        self.assertEqual(self.repo.count("products"), 5)
        self.assertEqual(self.repo.count("offers"), 5)

    def test_offers_carry_seeded_provenance(self):
        shopee.ingest_catalog(self.repo, limit=3)
        offs = self.repo.query("SELECT data_state, is_verified FROM offers")
        self.assertTrue(offs)
        self.assertTrue(all(o["data_state"] == "SEEDED" and o["is_verified"] == 0 for o in offs))

    def test_campaign_and_tracking_link(self):
        rows = shopee.ingest_catalog(self.repo, limit=3)
        off = rows[0]["offer"]["id"]
        cid = shopee.create_campaign(self.repo, off, name="t")
        link = shopee.create_tracking_link(self.repo, cid, off, rows[0]["target_url"])
        self.assertEqual(self.repo.count("campaigns"), 1)
        self.assertEqual(self.repo.count("tracking_links"), 1)
        self.assertTrue(link["tracking_link_id"].startswith("TL-"))
        self.assertIn("utm_source=shopee", link["utm_url"])
        # offline sprint: no real tracking id present → not monetizable (honest)
        self.assertFalse(link["ready_for_monetization"])


if __name__ == "__main__":
    unittest.main()

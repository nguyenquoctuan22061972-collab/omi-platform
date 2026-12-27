"""Tracking/attribution tests (offline, simulated). click→conversion→commission→revenue report."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "AFFOS", "core"))

from AFFOS.revenue_sprint.commerce import shopee   # noqa: E402
from AFFOS.revenue_sprint.tracking import revenue   # noqa: E402
from data_access import Repo  # noqa: E402


def _wire(n=5):
    repo = Repo(data_state="DRY_RUN")
    rows = shopee.ingest_catalog(repo, limit=n)
    by_offer = {r["offer"]["id"]: r for r in rows}
    links = []
    for r in rows:
        off = r["offer"]["id"]
        cid = shopee.create_campaign(repo, off, name=r["product"]["title"])
        links.append(shopee.create_tracking_link(repo, cid, off, r["target_url"]))
    store = revenue.new_store(repo)
    return repo, store, links, by_offer


class TestAttributionChain(unittest.TestCase):
    def test_click_conversion_counts(self):
        repo, store, links, by_offer = _wire(5)
        t = revenue.simulate_campaign_traffic(repo, store, links, by_offer,
                                              clicks_per_link=10, conv_rate=0.2)
        self.assertEqual(t["clicks"], 50)
        self.assertEqual(t["conversions"], 10)           # 2 per link × 5
        self.assertEqual(repo.count("click_events"), 50)
        self.assertEqual(repo.count("conversion_events"), 10)
        self.assertEqual(repo.count("commissions"), 10)

    def test_revenue_is_simulated_and_unverified(self):
        repo, store, links, by_offer = _wire(5)
        revenue.simulate_campaign_traffic(repo, store, links, by_offer, 10, 0.2)
        rep = revenue.revenue_report(repo)
        self.assertTrue(rep["simulated"])
        self.assertFalse(rep["verified"])
        self.assertEqual(rep["totals"]["revenue_label"], "SIMULATED_REVENUE")
        self.assertFalse(rep["totals"]["is_verified"])
        self.assertGreater(rep["totals"]["revenue"], 0)   # confirmed commissions counted

    def test_attribution_math_per_campaign(self):
        repo, store, links, by_offer = _wire(1)
        revenue.simulate_campaign_traffic(repo, store, links, by_offer, 10, 0.2)
        rep = revenue.revenue_report(repo)
        cid = list(rep["per_campaign"])[0]
        row = rep["per_campaign"][cid]
        off = by_offer[links[0]["offer_id"]]
        price = off["product"]["price"]; rate = off["commission_rate"]
        self.assertEqual(row["clicks"], 10)
        self.assertEqual(row["conversions"], 2)
        self.assertAlmostEqual(row["revenue"], round(price * rate, 2) * 2, places=2)
        self.assertAlmostEqual(row["cr"], 0.2, places=4)

    def test_rerun_is_idempotent(self):
        repo, store, links, by_offer = _wire(2)
        revenue.simulate_campaign_traffic(repo, store, links, by_offer, 10, 0.2)
        c1 = repo.count("commissions")
        # same simulation again → deterministic ids → skipped, no duplicate commissions
        revenue.simulate_campaign_traffic(repo, store, links, by_offer, 10, 0.2)
        self.assertEqual(repo.count("commissions"), c1)


if __name__ == "__main__":
    unittest.main()

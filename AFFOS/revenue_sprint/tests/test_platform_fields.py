"""Tests: every platform has link + API + SEO slots; SEO generator; is_configured honesty."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)

from AFFOS.revenue_sprint.commerce import platform_fields as F, platforms30 as P30  # noqa: E402


class TestFieldCoverage(unittest.TestCase):
    def test_all_30_have_link_api_seo(self):
        audit = F.audit_fields()
        self.assertEqual(len(audit), 30)
        for row in audit:
            self.assertTrue(row["has_link_slot"], row["id"])
            self.assertGreaterEqual(row["link_fields"], 1, row["id"])
            self.assertTrue(row["has_api_slot"], row["id"])
            self.assertGreaterEqual(row["api_fields"], 1, row["id"])     # every platform has ≥1 API slot
            self.assertTrue(row["has_seo_slot"], row["id"])
            self.assertGreaterEqual(row["seo_fields"], 5, row["id"])

    def test_param_platform_link_slot_is_code(self):
        lf = F.link_fields("amazon_us")
        names = [f["name"] for f in lf]
        self.assertIn("aff_code", names)

    def test_portal_platform_link_slot_is_dashboard_link(self):
        lf = F.link_fields("shopee")
        names = [f["name"] for f in lf]
        self.assertIn("dashboard_link", names)

    def test_rich_api_slots_for_known_apis(self):
        self.assertGreaterEqual(len(F.api_fields("impact")), 2)   # account_sid + auth_token
        self.assertGreaterEqual(len(F.api_fields("amazon_us")), 2)
        # secrets flagged
        self.assertTrue(any(f["secret"] for f in F.api_fields("cj")))

    def test_generic_api_slot_for_others(self):
        af = F.api_fields("tiki")      # not in _API_EXTRA → generic token slot
        self.assertEqual(len(af), 1)
        self.assertTrue(af[0]["secret"])


class TestSEO(unittest.TestCase):
    def test_build_seo_limits_and_slug(self):
        seo = F.build_seo({"title": "Máy lọc nước Premium cực sạch cho gia đình số đông",
                           "price": 4990000}, "shopee", keywords=["lọc nước", "gia đình"])
        self.assertLessEqual(len(seo["seo_title"]), 60)
        self.assertLessEqual(len(seo["meta_description"]), 160)
        self.assertRegex(seo["slug"], r"^[a-z0-9-]+$")          # ascii slug, no diacritics
        self.assertTrue(seo["keywords"])
        self.assertTrue(all(h.startswith("#") for h in seo["hashtags"]))
        self.assertIn("Shopee", seo["seo_title"])

    def test_seo_no_fabrication_without_price(self):
        seo = F.build_seo({"title": "Tai nghe"}, "amazon_us")
        self.assertNotIn("đ.", seo["meta_description"])          # no invented price


class TestIsConfigured(unittest.TestCase):
    def test_param_ready_when_code_filled(self):
        r = F.is_configured("amazon_us", {"aff_code": "mytag-20"})
        self.assertTrue(r["ready"])

    def test_portal_not_ready_without_link(self):
        r = F.is_configured("shopee", {})
        self.assertFalse(r["ready"])
        self.assertIn("dashboard_link", r["required"])


if __name__ == "__main__":
    unittest.main()

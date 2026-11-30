"""QA — AFF-KD-001 contracts & data classification (Phase 1/5). Pure spec; no network."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts          # noqa: E402
import provenance as core_provenance    # noqa: E402


class TestKdContracts(unittest.TestCase):
    def test_six_ranking_domains_present(self):
        for cap in ("product_ranking", "shop_ranking", "creator_ranking",
                    "video_ranking", "livestream_ranking", "category_ranking"):
            self.assertIn(cap, contracts.CAPABILITIES)

    def test_mandatory_classification_labels(self):
        self.assertEqual(
            contracts.ESTIMATED_LABELS,
            {"KALODATA_ESTIMATED_GMV", "KALODATA_ESTIMATED_SALES", "KALODATA_ESTIMATED_COMMISSION"})
        self.assertEqual(
            contracts.VERIFIED_ACTUAL_LABELS, {"VERIFIED_ACTUAL_REVENUE", "VERIFIED_ACTUAL_PAYOUT"})

    def test_kalodata_is_not_a_production_source(self):
        # The core invariant: a Kalodata estimate can never be real revenue.
        self.assertNotIn("kalodata", core_provenance.PRODUCTION_SOURCES)
        self.assertIn(contracts.ESTIMATE_DATA_STATE, core_provenance.NON_REAL_STATES)

    def test_estimate_vs_recognizable(self):
        self.assertTrue(contracts.is_estimate("KALODATA_ESTIMATED_GMV"))
        self.assertFalse(contracts.is_recognizable_revenue("KALODATA_ESTIMATED_GMV"))
        self.assertTrue(contracts.is_recognizable_revenue("VERIFIED_ACTUAL_REVENUE"))

    def test_capability_supported(self):
        self.assertTrue(contracts.capability_supported("product_ranking"))
        self.assertFalse(contracts.capability_supported("does_not_exist"))


if __name__ == "__main__":
    unittest.main()

"""QA — AFF-KD-001 CEO report assembly: estimate-only, offline, zero cost (Phase 3)."""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

from kalodata import report                      # noqa: E402
from kalodata.adapter import KalodataAdapter      # noqa: E402


class TestCeoReport(unittest.TestCase):
    def test_report_structure_and_integrity(self):
        rep = report.build_ceo_report(KalodataAdapter(env={}), market="VN", top_n=5,
                                       gmv_history={"2026-10": 100.0, "2026-11": 130.0})
        self.assertEqual(rep["market"], "VN")
        self.assertEqual(rep["currency"], "VND")
        self.assertIn("ESTIMATES", rep["report"])
        self.assertIn("not recognized revenue", rep["integrity"].lower())
        self.assertTrue(rep["data_source"]["all_estimates"])
        self.assertEqual(len(rep["product_opportunities"]), 5)
        self.assertEqual(rep["market_trend"]["direction"], "up")
        self.assertEqual(rep["cost"]["estimated_usd_spent"], 0.0)   # mock = zero real cost

    def test_report_is_json_serializable(self):
        rep = report.build_ceo_report(KalodataAdapter(env={}))
        json.dumps(rep)   # must not raise

    def test_affiliate_projections_are_labelled(self):
        rep = report.build_ceo_report(KalodataAdapter(env={}), top_n=5)
        for proj in rep["affiliate_projections"]:
            self.assertIn("NOT recognized revenue", proj["classification"])


if __name__ == "__main__":
    unittest.main()

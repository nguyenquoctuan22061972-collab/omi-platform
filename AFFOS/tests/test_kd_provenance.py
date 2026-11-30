"""QA — AFF-KD-001 provenance & REVENUE INTEGRITY (Phase 1/5).

The load-bearing test: a Kalodata estimate can NEVER be recognized as real revenue.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                 # noqa: E402
from kalodata import provenance as kd           # noqa: E402
import provenance as core                        # noqa: E402

RETRIEVED = "2026-11-30T00:00:00Z"


class TestKdProvenance(unittest.TestCase):
    def _stamp(self, label):
        return kd.stamp({"entity_id": "E1", "gmv_estimated": 999.0}, market="VN",
                        source_record_id="E1", observation_period="2026-11",
                        retrieved_at=RETRIEVED, classification=label)

    def test_estimate_is_never_real(self):
        rec = self._stamp(contracts.KALODATA_ESTIMATED_GMV)
        self.assertFalse(core.is_real(rec["_provenance"]["core_provenance"]))
        kd.assert_not_real(rec)  # must not raise

    def test_mandatory_metadata_preserved(self):
        rec = self._stamp(contracts.KALODATA_ESTIMATED_SALES)
        p = rec["_provenance"]
        for key in ("provider", "market", "source_record_id", "retrieved_at",
                    "observation_period", "data_classification", "core_provenance"):
            self.assertIn(key, p)
        self.assertEqual(p["provider"], "kalodata")
        self.assertEqual(p["market"], "VN")
        self.assertEqual(p["data_classification"], contracts.KALODATA_ESTIMATED_SALES)
        self.assertTrue(p["is_estimate"])

    def test_data_state_is_non_real(self):
        rec = self._stamp(contracts.KALODATA_ESTIMATED_COMMISSION)
        cp = rec["_provenance"]["core_provenance"]
        self.assertIn(cp["data_state"], core.NON_REAL_STATES)
        self.assertEqual(cp["source"], "kalodata")
        self.assertEqual(int(cp["is_verified"]), 0)

    def test_module_refuses_to_emit_verified_actual(self):
        with self.assertRaises(ValueError):
            self._stamp(contracts.VERIFIED_ACTUAL_REVENUE)

    def test_classify_metric(self):
        self.assertEqual(kd.classify_metric("estimated_gmv"), contracts.KALODATA_ESTIMATED_GMV)
        self.assertEqual(kd.classify_metric("commission_amount"), contracts.KALODATA_ESTIMATED_COMMISSION)
        self.assertEqual(kd.classify_metric("sales_volume"), contracts.KALODATA_ESTIMATED_SALES)


if __name__ == "__main__":
    unittest.main()

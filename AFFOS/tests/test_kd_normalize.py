"""QA — AFF-KD-001 normalization contract (Phase 1)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts, normalize        # noqa: E402
from kalodata.config import EndpointSpec          # noqa: E402

RETRIEVED = "2026-11-30T00:00:00Z"


def _resp(rows, cap=contracts.PRODUCT_RANKING):
    return contracts.ProviderResponse(
        capability=cap, market="VN", rows=rows, retrieved_at=RETRIEVED,
        observation_period="2026-11", is_mock=True)


class TestKdNormalize(unittest.TestCase):
    def test_passthrough_rows_normalized_and_stamped(self):
        resp = _resp([{"entity_id": "P1", "title": "Áo", "gmv_estimated": "1000", "rank": 1}])
        recs = normalize.normalize_response(resp, currency="VND")
        self.assertEqual(len(recs), 1)
        r = recs[0]
        self.assertEqual(r["entity_id"], "P1")
        self.assertEqual(r["gmv_estimated"], 1000.0)          # coerced to float
        self.assertEqual(r["_provenance"]["data_classification"], contracts.KALODATA_ESTIMATED_GMV)
        self.assertEqual(r["_provenance"]["core_provenance"]["currency"], "VND")

    def test_field_map_applied_for_live_spec(self):
        # Live rows use the provider's own field names; the operator-supplied field_map renames them.
        spec = EndpointSpec(path="/v1/product/rank",
                            field_map={"entity_id": "id", "title": "name", "gmv_estimated": "gmv"})
        resp = _resp([{"id": "X9", "name": "Quạt", "gmv": 500}])
        recs = normalize.normalize_response(resp, spec=spec)
        self.assertEqual(recs[0]["entity_id"], "X9")
        self.assertEqual(recs[0]["gmv_estimated"], 500.0)

    def test_missing_entity_id_gets_synthetic_srid(self):
        resp = _resp([{"title": "no id"}])
        recs = normalize.normalize_response(resp)
        self.assertTrue(recs[0]["_provenance"]["source_record_id"])

    def test_all_records_are_estimates_never_real(self):
        resp = _resp([{"entity_id": f"P{i}", "gmv_estimated": i} for i in range(5)])
        recs = normalize.normalize_response(resp)
        for r in recs:
            self.assertTrue(r["_provenance"]["is_estimate"])


if __name__ == "__main__":
    unittest.main()

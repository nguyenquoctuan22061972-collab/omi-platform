"""QA — Shopee DRY-RUN mapping (P1). Offline, no network, no credentials, no production API.

Verifies the additive path: Shopee report row -> ShopeeAffiliateReportMapper.normalize() (reused P0)
-> shopee_mapping.map_shopee_transaction() -> RevenueStore.write_conversion_chain() (reused durable
writer + reused idempotency). Proves: valid mapping, missing/invalid fields, duplicate/idempotency,
unresolved attribution, and that nothing is promoted to verified/eligible.
"""
import os
import sqlite3
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REPO = os.path.abspath(os.path.join(ROOT, ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, REPO)

import provenance  # noqa: E402
import revenue_store  # noqa: E402
import shopee_mapping  # noqa: E402
from data_access import Repo  # noqa: E402
from libs.affiliate.shopee import ShopeeAffiliateReportMapper  # noqa: E402  (reuse P0 normalizer)

FIELD_MAP = {
    "record_id": "report_id", "order_id": "order_sn", "status": "commission_status",
    "commission": "commission", "currency": "currency", "click_ref": "sub_id",
}
MAPPER = ShopeeAffiliateReportMapper(FIELD_MAP)


def raw(**ov):
    r = {"report_id": "R-1", "order_sn": "ORD-9", "commission_status": "APPROVED",
         "commission": "30.00", "currency": "VND", "sub_id": "click-abc"}
    r.update(ov)
    return r


class TestShopeeMapFields(unittest.TestCase):
    def test_valid_mapping_shape(self):
        a = shopee_mapping.map_shopee_transaction(MAPPER.normalize(raw()))
        self.assertEqual(a["source"], "shopee_affiliate_report")
        self.assertEqual(a["source_record_id"], "R-1")
        self.assertEqual(a["order_id"], "ORD-9")
        self.assertEqual(a["commission_amount"], "30.00")
        self.assertEqual(a["currency"], "VND")
        self.assertEqual(a["status"], "APPROVED")
        self.assertEqual(a["order_value"], 0)          # P0 normalizer emits none — not fabricated
        self.assertEqual(a["ts"], "")                  # P0 normalizer emits none — not fabricated

    def test_unresolved_attribution_click_ref_not_mapped_to_link(self):
        a = shopee_mapping.map_shopee_transaction(MAPPER.normalize(raw(sub_id="click-abc")))
        self.assertEqual(a["tracking_link_id"], "")    # never inferred from click_ref
        self.assertEqual(a["click_ref"], "click-abc")  # carried for traceability only
        self.assertFalse(a["attribution_resolved"])

    def test_no_click_ref_still_unresolved(self):
        fm = {k: v for k, v in FIELD_MAP.items() if k != "click_ref"}
        a = shopee_mapping.map_shopee_transaction(ShopeeAffiliateReportMapper(fm).normalize(raw()))
        self.assertEqual(a["tracking_link_id"], "")
        self.assertEqual(a["click_ref"], "")
        self.assertFalse(a["attribution_resolved"])

    def test_missing_required_field_raises(self):
        with self.assertRaises(ValueError):
            shopee_mapping.map_shopee_transaction({"source": "shopee_affiliate_report"})  # no srid
        with self.assertRaises(ValueError):
            shopee_mapping.map_shopee_transaction({"source_record_id": "R-1"})            # no source

    def test_invalid_values_rejected_upstream_by_normalizer(self):
        with self.assertRaises(ValueError):
            MAPPER.normalize(raw(commission="-5"))        # negative amount
        with self.assertRaises(ValueError):
            MAPPER.normalize(raw(currency="DONG"))        # not 3-letter ISO
        with self.assertRaises(ValueError):
            MAPPER.normalize(raw(commission_status="WAT"))  # unknown status


class TestShopeeToWriteChain(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(data_state="DRY_RUN")
        self.store = revenue_store.RevenueStore(self.repo.conn, "?")
        self.store.init_schema(with_commission_unique=True)

    def rows(self, n=2):
        return [MAPPER.normalize(raw(report_id=f"R-{i}", order_sn=f"ORD-{i}")) for i in range(1, n + 1)]

    def test_durable_write_stays_unverified(self):
        r = shopee_mapping.ingest_shopee_reports_durable(self.store, self.rows(2))
        self.assertEqual(r["written"], 2)
        self.assertEqual(r["data_state"], "DRY_RUN")
        self.assertFalse(r["attribution_resolved"])
        co = self.repo.query("SELECT * FROM commissions WHERE id='CO-R-1'")[0]
        self.assertEqual(float(co["amount"]), 30.0)    # numeric column coerces the decimal string
        self.assertEqual(co["source"], "shopee_affiliate_report")
        self.assertEqual(co["source_record_id"], "R-1")
        self.assertEqual(co["is_verified"], 0)         # writer enforces unverified
        self.assertFalse(provenance.is_real(co))       # DRY_RUN is never real revenue

    def test_idempotent_replay_no_duplicate(self):
        shopee_mapping.ingest_shopee_reports_durable(self.store, self.rows(2))
        r2 = shopee_mapping.ingest_shopee_reports_durable(self.store, self.rows(2))  # replay
        self.assertEqual(r2["skipped"], 2)
        self.assertEqual(self.repo.count("commissions"), 2)   # still no duplicate

    def test_duplicate_raises_when_not_skipping(self):
        a = shopee_mapping.map_shopee_transaction(self.rows(1)[0])
        self.assertTrue(self.store.write_conversion_chain(a))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.write_conversion_chain(a, on_duplicate="raise")
        self.assertEqual(self.repo.count("commissions"), 1)

    def test_malformed_row_counted_not_written(self):
        bad = [{"source": "shopee_affiliate_report"}]   # missing source_record_id
        r = shopee_mapping.ingest_shopee_reports_durable(self.store, bad)
        self.assertEqual(r["errors"], 1)
        self.assertEqual(r["written"], 0)
        self.assertEqual(self.repo.count("commissions"), 0)


if __name__ == "__main__":
    unittest.main()

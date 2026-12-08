"""QA — Shopee report normalization; no API calls or production revenue claims."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))
from libs.affiliate.shopee import ShopeeAffiliateReportMapper  # noqa: E402


FIELD_MAP = {
    "record_id": "report_id",
    "order_id": "order_no",
    "status": "commission_status",
    "commission": "commission_value",
    "currency": "currency_code",
    "click_ref": "sub_id",
}


class TestShopeeReportMapper(unittest.TestCase):
    def setUp(self):
        self.mapper = ShopeeAffiliateReportMapper(FIELD_MAP)

    def row(self, **overrides):
        value = {
            "report_id": "r-100",
            "order_no": "o-200",
            "commission_status": "approved",
            "commission_value": "12500.50",
            "currency_code": "VND",
            "sub_id": "affos-camp-1",
        }
        value.update(overrides)
        return value

    def test_normalizes_approved_report_without_claiming_verified_revenue(self):
        result = self.mapper.normalize(self.row())
        self.assertEqual(result["network"], "shopee")
        self.assertEqual(result["status"], "APPROVED")
        self.assertEqual(result["commission_amount"], "12500.50")
        self.assertEqual(result["click_ref"], "affos-camp-1")
        self.assertEqual(result["data_state"], "LIVE")
        self.assertEqual(result["is_verified"], 0)
        self.assertFalse(result["revenue_eligible"])

    def test_stable_idempotency_key(self):
        first = self.mapper.normalize(self.row())
        second = self.mapper.normalize(self.row())
        self.assertEqual(first["idempotency_key"], second["idempotency_key"])

    def test_different_report_ids_have_different_keys(self):
        first = self.mapper.normalize(self.row())
        second = self.mapper.normalize(self.row(report_id="r-101"))
        self.assertNotEqual(first["idempotency_key"], second["idempotency_key"])

    def test_status_aliases(self):
        self.assertEqual(self.mapper.normalize(self.row(commission_status="validated"))["status"], "APPROVED")
        self.assertEqual(self.mapper.normalize(self.row(commission_status="settled"))["status"], "PAID")
        self.assertEqual(self.mapper.normalize(self.row(commission_status="reversed"))["status"], "REVERSED")

    def test_unknown_status_rejected(self):
        with self.assertRaisesRegex(ValueError, "unsupported"):
            self.mapper.normalize(self.row(commission_status="maybe"))

    def test_missing_required_field_rejected(self):
        row = self.row()
        del row["order_no"]
        with self.assertRaisesRegex(ValueError, "order_id"):
            self.mapper.normalize(row)

    def test_invalid_amount_rejected(self):
        for value in ("NaN", "-1", "not-a-number"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.mapper.normalize(self.row(commission_value=value))

    def test_invalid_currency_rejected(self):
        with self.assertRaisesRegex(ValueError, "3-letter"):
            self.mapper.normalize(self.row(currency_code="VNDX"))

    def test_field_map_must_be_explicit(self):
        with self.assertRaisesRegex(ValueError, "field_map missing"):
            ShopeeAffiliateReportMapper({"record_id": "id"})

    def test_no_click_ref_is_allowed(self):
        mapper = ShopeeAffiliateReportMapper({k: v for k, v in FIELD_MAP.items() if k != "click_ref"})
        self.assertEqual(mapper.normalize(self.row())["click_ref"], "")


if __name__ == "__main__":
    unittest.main()

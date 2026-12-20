"""QA — Shopee report-push ingestion (P3-3b). Offline, no DB server, no network, no creds, DRY-RUN only.

B1-B7 + E1-E10 per SHOPEE_P3_3B_FINAL_SPEC. Reuses real auth-rbac JWT/RBAC, P0 mapper, P1 durable
writer, and the revenue_store idempotency. Proves DRY_RUN invariants: is_verified=0, attribution
unresolved, NOT YET VERIFIED; LIVE rejected; strict field_map; 422 rejected / 400 empty / 413 limits.
"""
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "..", "apps", "auth-rbac", "src"))

import shopee_report_api as sra  # noqa: E402
import revenue_store  # noqa: E402
from data_access import Repo  # noqa: E402
from auth import jwt_util  # noqa: E402

SECRET = "test-secret"
ENV = {"AUTH_SECRET": SECRET, "AFFOS_ENVIRONMENT": "production"}
FIELD_MAP = {"record_id": "report_id", "order_id": "order_sn", "status": "commission_status",
             "commission": "commission", "currency": "currency", "click_ref": "sub_id"}


def _tok(roles):
    return "Bearer " + jwt_util.encode({"sub": "svc-1", "roles": roles}, SECRET)


def _raw_row(i=1, status="APPROVED", commission="30.00", currency="VND"):
    return {"report_id": f"R-{i}", "order_sn": f"ORD-{i}", "commission_status": status,
            "commission": commission, "currency": currency, "sub_id": f"click-{i}"}


def _body(provider="shopee", mode="dry-run", field_map=FIELD_MAP, rows=None, drop_field_map=False):
    d = {"provider": provider, "mode": mode, "rows": rows if rows is not None else [_raw_row(1)]}
    if not drop_field_map:
        d["field_map"] = field_map
    return json.dumps(d).encode()


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(data_state="DRY_RUN")
        self.store = revenue_store.RevenueStore(self.repo.conn, "?")
        self.store.init_schema(with_commission_unique=True)
        self.rate = {}

    def _call(self, headers, body):
        return sra.handle_shopee_report(body, headers, ENV, store=self.store,
                                        rate_store=self.rate, clock=lambda: 1000.0)

    def _admin(self, body):
        return self._call({"Authorization": _tok(["Admin"])}, body)


class TestB(Base):
    def test_B1_valid_dry_run(self):
        code, r = self._admin(_body(rows=[_raw_row(1), _raw_row(2)]))
        self.assertEqual(code, 200)
        self.assertEqual(r["processing_status"], "completed")
        self.assertEqual(r["written"], 2)
        self.assertEqual(r["data_state"], "DRY_RUN")
        self.assertEqual(r["real_commerce_proof"], "NOT YET VERIFIED")
        co = self.repo.query("SELECT * FROM commissions WHERE id='CO-R-1'")[0]
        self.assertEqual(co["is_verified"], 0)

    def test_B2_authn_authz(self):
        self.assertEqual(self._call({}, _body())[0], 401)
        code, r = self._call({"Authorization": _tok(["Viewer"])}, _body())
        self.assertEqual(code, 403)
        self.assertIn("revenue:ingest", r["error"])

    def test_B3_missing_field_map_400(self):
        code, r = self._admin(_body(drop_field_map=True))
        self.assertEqual(code, 400)

    def test_B4_partial_row_failure(self):
        code, r = self._admin(_body(rows=[_raw_row(1), _raw_row(2, status="WAT")]))
        self.assertEqual(code, 200)
        self.assertEqual(r["processing_status"], "partial")
        self.assertEqual(r["written"], 1)
        self.assertEqual(r["errors"], 1)

    def test_B5_idempotency_and_dedupe(self):
        h = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "k1"}
        b = _body(rows=[_raw_row(1)])
        c1, r1 = self._call(h, b)
        c2, r2 = self._call(h, b)                       # same key + body -> replay
        self.assertEqual((c1, c2), (200, 200))
        self.assertEqual(r1, r2)
        c3, r3 = self._call(h, _body(rows=[_raw_row(9)]))  # same key, different body -> conflict
        self.assertEqual(c3, 409)
        # different key, same row -> row-level dedupe (skipped), no duplicate
        c4, r4 = self._call({"Authorization": _tok(["Admin"]), "Idempotency-Key": "k2"}, b)
        self.assertEqual(c4, 200)
        self.assertEqual(r4["written"], 0)
        self.assertEqual(r4["skipped"], 1)
        self.assertEqual(self.repo.count("commissions"), 1)

    def test_B6_live_rejected_403(self):
        code, r = self._admin(_body(mode="live"))
        self.assertEqual(code, 403)
        self.assertEqual(self.repo.count("commissions"), 0)

    def test_B7_attribution_unresolved(self):
        code, r = self._admin(_body(rows=[_raw_row(1)]))
        self.assertFalse(r["attribution_resolved"])
        ce = self.repo.query("SELECT * FROM click_events WHERE id='CE-R-1'")[0]
        self.assertEqual(ce["tracking_link_id"], "")


class TestE(Base):
    def test_E1_body_too_large_413(self):
        big = _raw_row(1); big["order_sn"] = "X" * 70000
        self.assertEqual(self._admin(_body(rows=[big]))[0], 413)

    def test_E2_rows_not_list_400(self):
        body = json.dumps({"provider": "shopee", "mode": "dry-run", "field_map": FIELD_MAP,
                           "rows": {"not": "a list"}}).encode()
        self.assertEqual(self._admin(body)[0], 400)

    def test_E3_empty_rows_400(self):
        self.assertEqual(self._admin(_body(rows=[]))[0], 400)

    def test_E4_too_many_rows_413(self):
        self.assertEqual(self._admin(_body(rows=[_raw_row(i) for i in range(1001)]))[0], 413)

    def test_E5_non_dict_row_counted(self):
        code, r = self._admin(_body(rows=[_raw_row(1), "oops"]))
        self.assertEqual(code, 200)
        self.assertEqual(r["processing_status"], "partial")
        self.assertEqual(r["errors"], 1)
        self.assertEqual(r["written"], 1)

    def test_E6_all_invalid_422(self):
        code, r = self._admin(_body(rows=[_raw_row(1, status="WAT"), _raw_row(2, currency="DONG")]))
        self.assertEqual(code, 422)
        self.assertEqual(r["processing_status"], "rejected")
        self.assertEqual(r["written"], 0)
        self.assertEqual(r["errors"], 2)

    def test_E7_pending_key_409(self):
        import hashlib
        b = _body(rows=[_raw_row(1)])
        key = "kp"
        self.store.reserve(key, hashlib.sha256(b).hexdigest())   # reserve, leave pending (not committed)
        code, r = self._call({"Authorization": _tok(["Admin"]), "Idempotency-Key": key}, b)
        self.assertEqual(code, 409)

    def test_E8_rate_limit_429(self):
        self.rate["svc-1"] = [1000.0] * 30                        # fill the window
        self.assertEqual(self._admin(_body())[0], 429)

    def test_E9_wrong_provider_400(self):
        self.assertEqual(self._admin(_body(provider="awin"))[0], 400)

    def test_E11_rate_limit_leaves_no_pending_key(self):
        # FIX-01: 429 must not leave a pending reservation that wedges retries.
        self.rate["svc-1"] = [1000.0] * 30
        h = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "rk"}
        code, _ = self._call(h, _body(rows=[_raw_row(1)]))
        self.assertEqual(code, 429)
        pend = self.repo.query("SELECT * FROM ingestion_idempotency WHERE idem_key='rk'")
        self.assertEqual(len(pend), 0)                      # no reservation created

    def test_E12_retry_same_key_after_rate_limit(self):
        # FIX-01: once the window clears, the same key processes normally (not stuck pending).
        self.rate["svc-1"] = [1000.0] * 30
        h = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "rk2"}
        b = _body(rows=[_raw_row(1)])
        self.assertEqual(self._call(h, b)[0], 429)
        self.rate["svc-1"] = []                             # window cleared
        code, r = self._call(h, b)
        self.assertEqual(code, 200)
        self.assertEqual(r["processing_status"], "completed")
        self.assertEqual(r["written"], 1)

    def test_E13_mapper_constructor_valueerror_400(self):
        # FIX-02: a ShopeeAffiliateReportMapper constructor ValueError maps to HTTP 400,
        # before any reservation (no pending key left).
        orig = sra.ShopeeAffiliateReportMapper

        class _Boom:
            def __init__(self, *a, **k):
                raise ValueError("boom")

        sra.ShopeeAffiliateReportMapper = _Boom
        try:
            h = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "mk"}
            code, r = self._call(h, _body(rows=[_raw_row(1)]))
        finally:
            sra.ShopeeAffiliateReportMapper = orig
        self.assertEqual(code, 400)
        self.assertIn("field_map", r["error"])
        self.assertEqual(len(self.repo.query("SELECT * FROM ingestion_idempotency WHERE idem_key='mk'")), 0)

    def test_E10_field_map_strict_400(self):
        bad_unknown = dict(FIELD_MAP); bad_unknown["evil"] = "x"
        self.assertEqual(self._admin(_body(field_map=bad_unknown))[0], 400)
        dup = dict(FIELD_MAP); dup["order_id"] = dup["record_id"]   # duplicate target column
        self.assertEqual(self._admin(_body(field_map=dup))[0], 400)


if __name__ == "__main__":
    unittest.main()

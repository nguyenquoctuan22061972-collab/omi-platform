"""QA — Shopee report-push P3-3b HARDENING (additive, offline, DRY-RUN only).

Covers the two CTO-identified hardening points, reusing the real auth-rbac JWT/RBAC, P0 mapper,
P1 durable writer and the revenue_store idempotency (NO second idempotency/writer engine):

  A. Unexpected DB errors during per-row write
     A1  one row's unexpected DB error is isolated; independent rows still written (partial).
     A2  after a per-row DB error the Idempotency-Key is NOT left pending: a retry replays a
         terminal response, never 409 pending.
     A3  an unexpected error AFTER reservation (audit failure) finalizes the key as rejected:
         the handler returns 500 and a retry replays 422, never 409 pending.
     A4  recovery: once the DB is healthy again a fresh request writes the row successfully.

  B. field_map whitespace
     B1  column names with leading/trailing whitespace are normalized so the mapper and the
         validator agree — the row normalizes and is written.
     B2  the same spaced field_map yields written=1 / errors=0 (no validator-vs-mapper mismatch).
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


def _body(rows=None, field_map=FIELD_MAP):
    d = {"provider": "shopee", "mode": "dry-run", "field_map": field_map,
         "rows": rows if rows is not None else [_raw_row(1)]}
    return json.dumps(d).encode()


class FlakyStore(revenue_store.RevenueStore):
    """Real RevenueStore whose write/audit can be made to raise UNEXPECTED (non-integrity) errors,
    to exercise the hardening without any real DB fault or network."""

    def __init__(self, conn, fail_srids=None, fail_audit=False):
        super().__init__(conn, "?")
        self.fail_srids = set(fail_srids or [])
        self.fail_audit = fail_audit
        self.audit_calls = 0

    def write_conversion_chain(self, action, data_state="DRY_RUN", on_duplicate="raise"):
        if str(action.get("source_record_id")) in self.fail_srids:
            raise RuntimeError("simulated unexpected DB error")
        return super().write_conversion_chain(action, data_state=data_state, on_duplicate=on_duplicate)

    def audit(self, event, actor, target, meta):
        self.audit_calls += 1
        if self.fail_audit:
            raise RuntimeError("simulated audit DB error")
        return super().audit(event, actor, target, meta)


def _store(fail_srids=None, fail_audit=False):
    repo = Repo(data_state="DRY_RUN")
    st = FlakyStore(repo.conn, fail_srids=fail_srids, fail_audit=fail_audit)
    st.init_schema(with_commission_unique=True)
    return st


def _call(store, body, headers=None):
    headers = headers or {"Authorization": _tok(["Admin"])}
    return sra.handle_shopee_report(body, headers, ENV, store=store,
                                    rate_store={}, clock=lambda: 1000.0)


class TestA_DBErrors(unittest.TestCase):
    def test_A1_one_row_db_error_isolated_others_written(self):
        store = _store(fail_srids={"R-2"})
        rows = [_raw_row(1), _raw_row(2), _raw_row(3)]
        code, resp = _call(store, _body(rows))
        self.assertEqual(code, 200)
        self.assertEqual(resp["processing_status"], "partial")
        self.assertEqual(resp["written"], 2)          # R-1 and R-3 survived
        self.assertEqual(resp["errors"], 1)           # only R-2 failed
        self.assertIn("R-2", [str(x) for x in resp["error_ids"]])
        self.assertEqual(resp["data_state"], "DRY_RUN")

    def test_A2_idem_not_pending_after_row_db_error(self):
        store = _store(fail_srids={"R-2"})
        rows = [_raw_row(1), _raw_row(2)]
        hdr = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "k-a2"}
        code1, resp1 = _call(store, _body(rows), hdr)
        self.assertEqual(code1, 200)
        self.assertEqual(resp1["processing_status"], "partial")
        # retry same key + same body: must REPLAY the terminal response, never 409 pending.
        code2, resp2 = _call(store, _body(rows), hdr)
        self.assertEqual(code2, 200)
        self.assertEqual(resp2["processing_status"], "partial")
        self.assertNotIn("still being processed", json.dumps(resp2))

    def test_A3_unexpected_batch_error_finalizes_key_not_pending(self):
        store = _store(fail_audit=True)                # audit throws AFTER reservation
        hdr = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "k-a3"}
        code1, resp1 = _call(store, _body([_raw_row(1)]), hdr)
        self.assertEqual(code1, 500)                   # guarded failure, not a crash
        # retry: key was finalized rejected -> replay 422, NOT 409 pending, NOT another 500.
        store.fail_audit = False
        code2, resp2 = _call(store, _body([_raw_row(1)]), hdr)
        self.assertEqual(code2, 422)
        self.assertEqual(resp2["processing_status"], "rejected")
        self.assertNotIn("still being processed", json.dumps(resp2))

    def test_A4_recovery_after_db_error(self):
        store = _store(fail_srids={"R-1"})
        code1, resp1 = _call(store, _body([_raw_row(1)]), {"Authorization": _tok(["Admin"]),
                                                           "Idempotency-Key": "k-a4a"})
        self.assertEqual(code1, 422)                   # all rows failed -> rejected
        self.assertEqual(resp1["written"], 0)
        store.fail_srids.clear()                        # DB recovered
        code2, resp2 = _call(store, _body([_raw_row(1)]), {"Authorization": _tok(["Admin"]),
                                                           "Idempotency-Key": "k-a4b"})
        self.assertEqual(code2, 200)
        self.assertEqual(resp2["processing_status"], "completed")
        self.assertEqual(resp2["written"], 1)


class TestB_FieldMapWhitespace(unittest.TestCase):
    SPACED = {"record_id": "  report_id ", "order_id": " order_sn", "status": "commission_status ",
              "commission": " commission ", "currency": "currency", "click_ref": " sub_id "}

    def test_B1_edge_whitespace_normalized_and_written(self):
        store = _store()
        code, resp = _call(store, _body([_raw_row(1)], field_map=self.SPACED))
        self.assertEqual(code, 200)
        self.assertEqual(resp["processing_status"], "completed")
        self.assertEqual(resp["written"], 1)
        self.assertEqual(resp["errors"], 0)

    def test_B2_validator_and_mapper_agree(self):
        store = _store()
        code, resp = _call(store, _body([_raw_row(1), _raw_row(2)], field_map=self.SPACED))
        self.assertEqual(code, 200)
        self.assertEqual(resp["written"], 2)
        self.assertEqual(resp["errors"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""QA — Shopee runtime route integration (P3-3a). Offline, no DB, no network, no creds.

Proves provider=shopee is recognised by the existing /ingest contract and dispatches to the P2
gated entrypoint (STOP-only): dry-run and live both STOP, executed=False, NOT YET VERIFIED, no rows,
no LIVE transport. Reuses the real auth-rbac JWT + RBAC matrix. AWIN/Impact behavior unchanged.
"""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, os.path.join(ROOT, "core"))
sys.path.insert(0, os.path.join(ROOT, "..", "apps", "auth-rbac", "src"))

import revenue_api  # noqa: E402
from auth import jwt_util  # noqa: E402

SECRET = "test-secret"
ENV = {"AUTH_SECRET": SECRET, "AFFOS_ENVIRONMENT": "production"}   # DRY-RUN (no DATABASE_URL)
WINDOW = {"start": "2026-10-01", "end": "2026-10-06"}
NOW = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)


def _tok(roles):
    return "Bearer " + jwt_util.encode({"sub": "svc-1", "roles": roles}, SECRET)


def _body(provider="shopee", mode="dry-run", **kw):
    base = {"provider": provider, "mode": mode, "window": WINDOW}
    base.update(kw)
    return json.dumps(base).encode()


def _active_approval(provider):
    return [{"provider": provider, "environment": "production", "status": "active",
             "window_start": (NOW - timedelta(hours=1)).isoformat(),
             "window_end": (NOW + timedelta(hours=1)).isoformat(),
             "expires_at": (NOW + timedelta(hours=1)).isoformat()}]


class TestShopeeRoute(unittest.TestCase):
    def setUp(self):
        self.idem, self.audit, self.appr, self.rate = {}, [], [], {}

    def _ingest(self, headers, body, approvals=None):
        return revenue_api.handle_ingest(body, headers, ENV, idem_store=self.idem,
                                         audit_sink=self.audit, approvals=approvals or self.appr,
                                         rate_store=self.rate, clock=lambda: 1000.0, now=NOW)

    def test_R1_provider_recognised(self):
        code, r = self._ingest({"Authorization": _tok(["Admin"])}, _body())
        self.assertNotEqual(code, 400)                      # not "provider must be one of …"
        self.assertEqual(code, 200)
        self.assertNotIn("provider must be one of", json.dumps(r))

    def test_R2_missing_token_401(self):
        self.assertEqual(self._ingest({}, _body())[0], 401)

    def test_R3_missing_permission_403(self):
        code, r = self._ingest({"Authorization": _tok(["Viewer"])}, _body())
        self.assertEqual(code, 403)
        self.assertIn("revenue:ingest", r["error"])

    def test_R4_dry_run_stops_not_verified(self):
        code, r = self._ingest({"Authorization": _tok(["Admin"])}, _body(mode="dry-run"))
        self.assertEqual(code, 200)
        self.assertEqual(r["status"], "stopped")            # executed=False
        self.assertEqual(r["provider"], "shopee")
        self.assertEqual(r["ingested"], 0)
        self.assertEqual(r["real_commerce_proof"], "NOT YET VERIFIED")

    def test_R5_live_with_approval_still_stops(self):
        code, r = self._ingest({"Authorization": _tok(["Admin"])}, _body(mode="live"),
                               approvals=_active_approval("shopee"))
        self.assertEqual(code, 200)                         # passes 424 approval gate…
        self.assertEqual(r["status"], "stopped")            # …but still STOPs (no live client / transport None)
        self.assertEqual(r["ingested"], 0)
        self.assertEqual(r["repository_mode"], "DRY-RUN")   # no DATABASE_URL -> never LIVE repo
        self.assertEqual(r["real_commerce_proof"], "NOT YET VERIFIED")

    def test_R6_duplicate_idempotency_key_replays(self):
        h = {"Authorization": _tok(["Admin"]), "Idempotency-Key": "k-shopee-1"}
        c1, r1 = self._ingest(h, _body())
        c2, r2 = self._ingest(h, _body())
        self.assertEqual((c1, c2), (200, 200))
        self.assertEqual(r1, r2)                            # identical cached body

    def test_R7_awin_and_impact_unchanged(self):
        ca, ra = self._ingest({"Authorization": _tok(["Admin"])}, _body(provider="awin"))
        self.assertEqual(ca, 200)
        self.assertEqual(ra["status"], "stopped")           # awin dry-run still stops as before
        ci, ri = self._ingest({"Authorization": _tok(["Admin"])}, _body(provider="impact"))
        self.assertEqual(ci, 403)                           # impact still disabled
        self.assertIn("disabled", ri["error"].lower())


if __name__ == "__main__":
    unittest.main()
